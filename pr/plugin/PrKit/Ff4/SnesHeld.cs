#if PRKIT_PORTS
using System;
using System.Collections.Generic;
using System.Linq;
using HarmonyLib;
using Last.Battle;
using PrKit.Ai;

namespace PrKit.Ff4
{
    // The last fight begins as a scene: nobody in the party is asked for a command before the last of the helpers has come
    // (03/A37B waits for $38F7; tools/ff4_helpers.py). The gauges stand until then, and are full as soon as it is over.
    public static class SnesHeld
    {
        const float Full = 100f;
        static readonly Dictionary<int, HashSet<int>> battles = new Dictionary<int, HashSet<int>>();
        static HashSet<int> until;

        public static string Apply(Harmony h)
        {
            if (SnesBattle.Part("held") is { } rows)
                foreach (var b in rows.EnumerateObject()) battles[int.Parse(b.Name)] = b.Value.EnumerateArray().Select(a => a.GetInt32()).ToHashSet();
            if (battles.Count == 0) return "none";
            BattleLifecycle.Exited += _ => until = null;
            return $"{battles.Count} battles: " + new HookGroup(h, typeof(SnesHeld), "FF IV held party")
                .Add(typeof(BattleController), "InitBattleFormation", postfix: nameof(Formation_Postfix))
                .Add(typeof(BattleProgressATB), "IsNextTurn", postfix: nameof(Turn_Postfix)).Apply();
        }

        static BattleProgressATB Gauges => BattlePlugManager.Instance()?.BattleProgress?.TryCast<BattleProgressATB>();

        // The game has just set everyone's gauge; one frame later it asks whoever begins with a full one for a command.
        public static void Formation_Postfix()
        {
            until = null;
            try
            {
                var battle = BattlePlugManager.Instance();
                int party = BattleLedger.PartyId(battle) ?? 0;
                // only a monster on its SNES script does the act that ends it
                if (!battles.TryGetValue(party, out var acts) || !BattleProbes.Enemies().Any(u => u.GetMonster()?.Id is int id && SnesAiPort.Dialect?.Runs(id) == true)) return;
                until = acts;
                foreach (var u in BattleProbes.Players()) Hold(u, true);
                Kit.Info($"[ff4battle] battle {party}: the party waits for ability {string.Join(" or ", acts)}");
            }
            catch (Exception e) { Hooks.WarnOnce("ff4 held party", e); }
        }

        // Whoever begins with a full gauge is first in the queue for a command all the same, and would have the window open for
        // the whole scene: while the party waits it is nobody's turn.
        public static void Turn_Postfix(BattleUnitData __0, ref bool __result)
        {
            if (until == null || !__result) return;
            try { if (__0?.TryCast<BattlePlayerData>() != null) __result = false; }
            catch (Exception e) { Hooks.WarnOnce("ff4 held turn", e); }
        }

        internal static void Acted(int ability)
        {
            if (until == null || !until.Contains(ability)) return;
            until = null;
            foreach (var u in BattleProbes.Players()) Hold(u, false);
            Kit.Info("[ff4battle] the party gets its turns");
        }

        static void Hold(BattleUnitData who, bool on)
        {
            if (on) Gauges?.SetNotUpdateATBGaugeUnit(who); else Gauges?.RemoveNotUpdateATBGaugeUnit(who);
            Gauges?.ChangeATBGaugeByUnitData(who, !on && SnesActs.Stands(who) ? Full : 0);
        }
    }
}
#endif
