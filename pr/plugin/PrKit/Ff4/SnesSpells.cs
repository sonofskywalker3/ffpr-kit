#if PRKIT_PORTS
using System;
using HarmonyLib;
using Last.Battle;
using Last.Data.Master;
using Last.Defaine;
using Last.Systems;

namespace PrKit.Ff4
{
    // The game counts a spell as the SNES does (ClacExecuteFF4.MagicExecution: power x 4, or x 8 for a summons, up to half of
    // it more, the elements, less the defence, times the hits, shared), but for three things that this puts right wherever a
    // port has the SNES's "fight":
    //   * the part that is rolled: up to half the power, but no more than 255 (03/C9AF, vanilla's too). The game rolls half
    //     of any power, so whatever has 128 or more (a summons 64) did up to a third too much. The dice are SnesBattle.Dice, so `ff4calc on low|high` forces a spell too.
    //   * a spell of the twins together has the mind of the one who casts it (Cmd_20). The game adds the other's.
    //   * a monster's spell on a monster, a cure too, loses the target's magic defence in each hit (03/D083: only from the
    //     party to the party there is none). The game takes off nothing between two of a kind.
    public static class SnesSpells
    {
        const int MostMore = 255, TypeColumn = 4;        // ability.csv: id, sort_id, ability_lv, ability_group_id, type_id

        static bool inside;
        static Ability pair;

        // the last spell counted was a plain one: power, dice and defence, not a value of its own
        internal static bool Plain { get; private set; }

        public static string Apply(Harmony h)
        {
            if (!SnesFight.On) return "none";
            var calc = typeof(CalcControllerProvider);
            return new HookGroup(h, typeof(SnesSpells), "FF IV SNES spells")
                .Add(calc, "GetMagicStatus", prefix: nameof(Plain_Prefix), postfix: nameof(Leave_Postfix), priority: Priority.First)
                .Add(calc, "GetRecoveryStatus", prefix: nameof(Plain_Prefix), postfix: nameof(Leave_Postfix), priority: Priority.First)
                .Add(calc, "GetFixedBaseValueMagicStatus", prefix: nameof(Own_Prefix), postfix: nameof(Leave_Postfix), priority: Priority.First)
                .Add(calc, "GetFixedBaseValueRecoveryStatus", prefix: nameof(Own_Prefix), postfix: nameof(Leave_Postfix), priority: Priority.First)
                .Add(typeof(global::CommonUtility), "GetRandPlus", prefix: nameof(Roll_Prefix), args: new[] { typeof(int) })
                .Apply().ToString();
        }

        public static void Plain_Prefix(CalcControllerProvider __instance) => Enter(__instance, true);
        public static void Own_Prefix(CalcControllerProvider __instance) => Enter(__instance, false);

        static void Enter(CalcControllerProvider calc, bool plain)
        {
            (inside, Plain) = (true, plain);
            try
            {
                Together();
                var a = calc.ability;
                if (a == null || a.TypeId != (int)AbilityType.PairSkill) return;
                a.ValueIntList[TypeColumn] = (int)AbilityType.Black;
                pair = a;
            }
            catch (Exception e) { Hooks.WarnOnce("ff4 spells", e); }
        }

        public static void Leave_Postfix()
        {
            inside = false;
            try { Together(); }
            catch (Exception e) { Hooks.WarnOnce("ff4 spells", e); }
        }

        // the row as it was
        static void Together()
        {
            if (pair == null) return;
            pair.ValueIntList[TypeColumn] = (int)AbilityType.PairSkill;
            pair = null;
        }

        public static bool Roll_Prefix(int max, ref int __result)
        {
            if (!inside) return true;
            __result = SnesBattle.Dice(0, Math.Min(max, MostMore));
            return false;
        }
    }
}
#endif
