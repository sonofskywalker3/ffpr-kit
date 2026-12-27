#if PRKIT_PORTS
using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using HarmonyLib;
using Last.Battle;
using Last.Data.Master;
using Last.Systems;

namespace PrKit.Ff4
{
    // Salve by the SNES's rule ("salve" of the port's "ff4_battle"; the remaster shares one Potion among the party):
    //   {"heals": {"<content used up>": <content>}, "command": 23, "one": [content..], "raises": [content..]}
    // heals: what is used up heals everyone as much as that item heals one. command: a command that takes an item
    // from the list (a port gives Salve such a row once a switch is set) uses it on the whole party, but for the ones in "one";
    // the fallen are only in it for an item that raises.
    public static class SnesSalve
    {
        static readonly Dictionary<int, int> heals = new Dictionary<int, int>();
        static HashSet<int> one = new HashSet<int>(), raises = new HashSet<int>();
        static int command;

        public static string Apply(Harmony h)
        {
            if (SnesBattle.Part("salve") is not JsonElement r) return "the game's own";
            if (r.TryGetProperty("heals", out var list)) foreach (var p in list.EnumerateObject()) heals[int.Parse(p.Name)] = p.Value.GetInt32();
            command = SnesBattle.Number(r, "command");
            (one, raises) = (SnesBattle.Numbers(r, "one"), SnesBattle.Numbers(r, "raises"));
            bool spreads = command > 0 && BattleActCreation.Observe(h, Spread);
            return new HookGroup(h, typeof(SnesSalve), "FF IV SNES Salve")
                .Add(typeof(CalcControllerProvider), "GetFixedRecoveryStatus", postfix: nameof(Shared_Postfix), args: new[] { typeof(int) }).Apply() +
                (spreads ? $"; command {command} takes items for everyone" : "");
        }

        // the healing the game divides by the party's number: Salve's alone
        public static void Shared_Postfix(CalcControllerProvider __instance, ICalcResult __result)
        {
            try
            {
                int content = __instance.item?.ContentId ?? 0;
                if (__result == null || __result.GetHitType() == HitType.Miss || !heals.TryGetValue(content, out int like) || PrKit.Master.Get<Content>(like) is not Content c || PrKit.Master.Get<Item>(c.TypeValue) is not Item item) return;
                int before = __result.GetValue(true);
                __result.SetValue(Math.Sign(before == 0 ? 1 : before) * item.StandardValue);
                SnesBattle.Tell(() => $"salve on {Harness.Who(SnesBattle.UnitOf(__instance.target))}: {before} -> {item.StandardValue}");
            }
            catch (Exception e) { Hooks.WarnOnce("ff4 salve", e); }
        }

        static void Spread(BattleActData act)
        {
            var items = act?.itemList;
            if (act?.Command?.Id != command || items == null || items.Count == 0 || items[0] == null || one.Contains(items[0].ContentId)) return;
            var at = act.TargetUnitDatas;
            if (at == null || at.Length == 0 || at[0]?.TryCast<BattlePlayerData>() == null) return;      // on the monsters: as aimed
            var all = BattleProbes.Players().Where(u => SnesActs.Stands(u) || raises.Contains(items[0].ContentId)).ToList();
            if (all.Count < 2) return;
            act.ChangeTargetUnits(SnesActs.Array(all));
            act.SetTargetType(BattleActData.TargetType.AllMember);
            SnesBattle.Tell(() => $"salve: content {items[0].ContentId} on {all.Count}");
        }
    }
}
#endif
