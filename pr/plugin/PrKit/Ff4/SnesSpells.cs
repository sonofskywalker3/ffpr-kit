#if PRKIT_PORTS
using System;
using System.Collections.Generic;
using HarmonyLib;
using Last.Battle;
using Last.Battle.Function;
using Last.Data.Master;
using Last.Defaine;
using Last.Defaine.Master;
using Last.Systems;

namespace PrKit.Ff4
{
    // The game counts a spell as the SNES does (ClacExecuteFF4.MagicExecution: power x 4, or x 8 for a summons, up to half of
    // it more, the elements, less the defence, times the hits, shared), but for these, put right wherever a port has the
    // SNES's "fight":
    //   * the part that is rolled: up to half the power, but no more than 255 (03/C9AF, vanilla's too). The game rolls half
    //     of any power, so whatever has 128 or more (a summons 64) did up to a third too much. The dice are SnesBattle.Dice:
    //     `ff4calc on low|high` forces a spell too.
    //   * a spell of the twins together has the mind of the one who casts it (Cmd_20). The game adds the other's.
    //   * a monster's spell on a monster, a cure too, loses the target's magic defence in each hit (03/D083: only from the
    //     party to the party there is none). The game takes off nothing between two of a kind.
    //   * a status is tried as often as a spell hits (mind / 4 + 1; once where the attack says so, "one_try"), and evaded as
    //     often as the target may; the game tries and evades once (AddConditionExection). Several statuses share one roll.
    //     What a command puts on one's own side (a guard, a hiding) isn't rolled at all, however blind its user.
    //   * a raise can fail in the same way (one try): nobody gets up. The game never rolls for it.
    //   * who evades a quarter better is told by the caster's place, not the target's (03/D0B9), and some attacks of monsters
    //     always land once (SnesMonsters.Left).
    public static class SnesSpells
    {
        const int MostMore = 255, Percent = 98, Never = 1000, Most = 255;
        const int Down = (int)ConditionType.UnableFight;
        const int TypeColumn = 4;                        // ability.csv: id, sort_id, ability_lv, ability_group_id, type_id

        static bool inside;                              // the game counts a spell
        static int fed = -1, rolls;                      // its hits are known: that many of its first rolls hit, no other
        static Ability pair;
        static CalcControllerProvider status;            // the game counts a status, and whether it takes
        static bool? takes;
        static readonly HashSet<IntPtr> down = new HashSet<IntPtr>();       // whom a raise has just failed

        // the last spell counted was a plain one: power, dice and defence, not a value of its own
        internal static bool Plain { get; private set; }
        // statuses are rolled here, evasion and all
        internal static bool Statuses { get; private set; }

        public static string Apply(Harmony h)
        {
            if (!SnesFight.On) return "none";
            var calc = typeof(CalcControllerProvider);
            var spells = new HookGroup(h, typeof(SnesSpells), "FF IV SNES spells")
                .Add(calc, "GetMagicStatus", prefix: nameof(Magic_Prefix), postfix: nameof(Leave_Postfix), priority: Priority.First)
                .Add(calc, "GetRecoveryStatus", prefix: nameof(Recovery_Prefix), postfix: nameof(Leave_Postfix), priority: Priority.First)
                .Add(calc, "GetFixedBaseValueMagicStatus", prefix: nameof(Own_Prefix), postfix: nameof(Leave_Postfix), priority: Priority.First)
                .Add(calc, "GetFixedBaseValueRecoveryStatus", prefix: nameof(Own_Prefix), postfix: nameof(Leave_Postfix), priority: Priority.First)
                .Add(typeof(global::CommonUtility), "GetRandPlus", prefix: nameof(Roll_Prefix), args: new[] { typeof(int) })
                .Apply();
            var statuses = new HookGroup(h, typeof(SnesSpells), "statuses")
                .Add(calc, "GetAddConditionStatus", prefix: nameof(Status_Prefix), postfix: nameof(Status_Postfix), priority: Priority.First, args: new[] { typeof(int) })
                .Add(calc, "GetAddConditionStatus", prefix: nameof(Status_Prefix), postfix: nameof(Status_Postfix), priority: Priority.First,
                     args: new[] { typeof(Il2CppInterop.Runtime.InteropTypes.Arrays.Il2CppStructArray<int>) })
                .Add(calc, "GetFixedStatus", postfix: nameof(Sure_Postfix), args: new[] { typeof(HitType) })
                .Add(typeof(ClacExecuteFF4), "AddConditionExection", prefix: nameof(Takes_Prefix))
                .Add(calc, "GetRecoveryCondition", postfix: nameof(Raise_Postfix))
                .Add(calc, "GetFixedResultValueRecoveryStatus", postfix: nameof(Raised_Postfix))
                .Add(typeof(RecoveryConditionFunction), "UpdateParameter", prefix: nameof(Stays_Prefix))
                .Apply();
            Statuses = statuses.Success;
            return $"{spells}; {statuses}";
        }

        public static void Magic_Prefix(CalcControllerProvider __instance, int baseHitRate) => Enter(__instance, true, baseHitRate == 0);
        public static void Recovery_Prefix(CalcControllerProvider __instance) => Enter(__instance, true, false);
        public static void Own_Prefix(CalcControllerProvider __instance) => Enter(__instance, false, false);

        static void Enter(CalcControllerProvider calc, bool plain, bool known)
        {
            (inside, Plain, fed, rolls) = (true, plain, -1, 0);
            try
            {
                Together();
                var a = calc.ability;
                if (a == null) return;
                if (a.TypeId == (int)AbilityType.PairSkill)
                {
                    a.ValueIntList[TypeColumn] = (int)AbilityType.Black;
                    pair = a;
                }
                if (known && calc.item == null && calc.userCharaData == null && SnesMonsters.IsHero(calc.target))
                    fed = SnesMonsters.Left(calc, SnesFightRules.Hits(Rate(calc), Mind(calc) / 4 + 1, SnesBattle.Dice), out _);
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
            __result = max == Percent && fed >= 0 ? (rolls++ < fed ? 0 : Never) : SnesBattle.Dice(0, Math.Min(max, MostMore));
            return false;
        }

        // the caster's mind for this spell, and how surely it hits
        internal static int Mind(CalcControllerProvider calc) =>
            calc.userCharaData == null ? calc.attack.ConfirmedMagic()
            : calc.ability.TypeId == (int)AbilityType.White && !SnesMonsters.ByWisdom(calc.ability.Id) ? calc.attack.ConfirmedSpirit() : calc.attack.ConfirmedIntelligence();

        static int Rate(CalcControllerProvider calc)
        {
            int rate = Math.Min(Most, calc.ability.AccuracyRate + Mind(calc) / 2);
            if (SnesFight.Statuses(calc.attack).Contains((int)ConditionType.Blind)) rate /= 2;
            return SnesRanks.First(calc.attack, calc.isUserLeader) ? Math.Min(Most, rate * 5 / 4) : rate;
        }

        public static void Status_Prefix(CalcControllerProvider __instance) => (status, takes) = (__instance, null);

        public static void Status_Postfix() => status = null;

        // a status marked as sure (the function's second value is 1; most items') is never rolled: the game asks for a plain hit.
        // By its record a boss or a kind may still be safe from it. A raise asks for a plain hit too, of somebody who is down
        // (GetRecoveryCondition is for who isn't) and of the undead, whom it kills.
        public static void Sure_Postfix(CalcControllerProvider __instance, HitType hitType, ICalcResult __result)
        {
            try
            {
                if (hitType == HitType.Miss || __result == null || __instance?.target == null) return;
                if (SnesRecords.Barred(__instance)) SnesMonsters.Miss(__result);
                else if (SnesFight.Statuses(__instance.target).Contains(Down) || SnesRecords.Raises(__instance)) Raise_Postfix(__instance, Down, __result);
            }
            catch (Exception e) { Hooks.WarnOnce("ff4 statuses", e); }
        }

        public static bool Takes_Prefix(ref int __result)
        {
            var calc = status;
            if (calc?.attack == null || calc.target == null) return true;
            try
            {
                takes ??= SnesRecords.Takes(calc);   // an act counted by its record: with the hits of its number
                if (takes is bool sure)
                {
                    __result = (int)(sure ? HitType.Hit : HitType.Miss);
                    return false;
                }
                if (calc.ability == null || calc.item != null) return true;
                int type = calc.ability.TypeId;
                bool command = calc.userCharaData != null && type >= (int)AbilityType.Dark && type != (int)AbilityType.PairSkill;
                if (type == (int)AbilityType.Fight || command && !SnesMonsters.IsHero(calc.target)) return true;
                takes = command || Takes(calc);
                __result = (int)(takes == true ? HitType.Hit : HitType.Miss);
                return false;
            }
            catch (Exception e) { Hooks.WarnOnce("ff4 statuses", e); return true; }
        }

        public static void Raise_Postfix(CalcControllerProvider __instance, int conditionId, ICalcResult __result)
        {
            var calc = __instance;
            try
            {
                if (conditionId != Down || __result == null || __result.GetHitType() == HitType.Miss) return;
                if (calc.ability == null || calc.item != null || calc.attack == null || SnesBattle.UnitOf(calc.target) == null) return;
                down.Remove(calc.target.Pointer);
                if (calc.ability.TypeId >= (int)AbilityType.Dark || (SnesRecords.Takes(calc) ?? Takes(calc))) return;
                SnesMonsters.Miss(__result);
                down.Add(calc.target.Pointer);
            }
            catch (Exception e) { Hooks.WarnOnce("ff4 raise", e); }
        }

        // the game takes the condition away whatever came of it, and gives it to the undead
        public static bool Stays_Prefix(RecoveryConditionFunction __instance)
        {
            try { return __instance.GetCalcResult()?.GetHitType() != HitType.Miss; }
            catch (Exception e) { Hooks.WarnOnce("ff4 raise", e); return true; }
        }

        // the HP that go with a raise
        public static void Raised_Postfix(CalcControllerProvider __instance, ICalcResult __result)
        {
            try { if (down.Count > 0 && __instance.item == null && __instance.target != null && down.Remove(__instance.target.Pointer)) SnesMonsters.Miss(__result); }
            catch (Exception e) { Hooks.WarnOnce("ff4 raise", e); }
        }

        static bool Takes(CalcControllerProvider calc)
        {
            int ability = calc.ability.Id, rate = Rate(calc), tries = SnesMonsters.OneTry(ability) ? 1 : Mind(calc) / 4 + 1;
            int landed = SnesFightRules.Hits(rate, tries, SnesBattle.Dice), left = SnesMonsters.Left(calc, landed, out int evaded);
            SnesBattle.Tell(() => $"status {Harness.Who(SnesBattle.UnitOf(calc.attack))} -> {Harness.Who(SnesBattle.UnitOf(calc.target))} ability {ability}: " +
                                  $"rate {rate} x{tries}, landed {landed} evaded {evaded}: {(left > 0 ? "takes" : "a miss")}");
            return left > 0;
        }
    }
}
#endif
