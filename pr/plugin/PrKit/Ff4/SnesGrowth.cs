#if PRKIT_PORTS
using System;
using System.Collections.Generic;
using HarmonyLib;
using Last.Battle.Function;
using Last.Data;

namespace PrKit.Ff4
{
    // Items that raise more of a character's numbers for good than the remaster's row can say (it has one function an item).
    // "growth" of the port's "ff4_battle": {"<content>": {"stats": ["Power", "Vitality"..], "add": 1, "most": 255}}
    // The row's own function (its HP or MP) stays the game's; these come with it.
    public static class SnesGrowth
    {
        static readonly Dictionary<int, (string[] Stats, int Add, int Most)> items = new Dictionary<int, (string[], int, int)>();

        public static string Apply(Harmony h)
        {
            foreach (var (content, r) in SnesBattle.Rows("growth"))
                items[content] = (SnesBattle.Texts(r, "stats"), SnesBattle.Number(r, "add", 1), SnesBattle.Number(r, "most", 255));
            if (items.Count == 0) return "none";
            return $"{new HookGroup(h, typeof(SnesGrowth), "FF IV items that raise numbers").Add(typeof(PersistanceParameterFixedFunction), "UpdateParameter", postfix: nameof(Used_Postfix)).Apply()}; {items.Count} items";
        }

        public static void Used_Postfix(PersistanceParameterFixedFunction __instance)
        {
            try
            {
                if (!items.TryGetValue(__instance.item?.ContentId ?? 0, out var grows) || __instance.target?.TryCast<PlayerCharacterParameter>() is not { } who) return;
                foreach (string stat in grows.Stats)
                {
                    var (own, more) = (AccessTools.Property(typeof(CharacterParameterBase), "Base" + stat), AccessTools.Property(typeof(PlayerCharacterParameter), "Addtional" + stat));
                    int before = (int)more.GetValue(who), now = (int)own.GetValue(who) + before;
                    if (now < grows.Most) more.SetValue(who, before + Math.Min(grows.Add, grows.Most - now));
                }
                Kit.Info($"[ff4battle] item {__instance.item.ContentId} raises {string.Join(", ", grows.Stats)} by {grows.Add}");
            }
            catch (Exception e) { Hooks.WarnOnce("ff4 item growth", e); }
        }
    }
}
#endif
