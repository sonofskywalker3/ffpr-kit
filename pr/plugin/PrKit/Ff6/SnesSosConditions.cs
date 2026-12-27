using System;
using System.Collections.Generic;
using HarmonyLib;
using Last.Battle;
using ConditionType = global::Last.Defaine.ConditionType;

namespace PrKit.Ff6
{
    // SOS equipment the PR has no condition function for. The SNES (C2/0A4A-0A90) casts a spell on a character
    // who falls to Near Fatal while wearing a relic with item byte 13 bit 0 (Shell), bit 1 (Safe) or bit 2
    // (vanilla Rflect, which no vanilla item sets; Brave New World's Zephyr Cape: Haste), once until the wearer
    // is KO'd (C2/4603: $3205 bit 1 re-arms). The PR builds the first two from wear conditions
    // (ShellDying/ProteusDying, port_effects.CONDITION_BITS; SnesSosRelics re-arms them) and has none for bit 2,
    // so a mod's Zephyr Cape did nothing at low HP. A mod gives Rules: PR armor id -> the conditions its spell
    // sets (BNW: Zephyr Cape -> Haste); after each action, a party member who is Dying, wears one and is armed
    // gets them (Slow lifted with Haste, as the SNES's Haste does), and is armed again once KO'd. No spell
    // animation: the statuses only.
    public static class SnesSosConditions
    {
        public static Func<bool> On = () => false;
        public static string Tag = "[sos]";
        public static readonly Dictionary<int, ConditionType[]> Rules = new Dictionary<int, ConditionType[]>();
        public static int Fired;                          // tests
        public static string LastNote = "";

        static readonly HashSet<int> spent = new HashSet<int>();   // character status ids that used theirs
        static IntPtr battle;

        public static void Apply(Harmony h)
        {
            if (!BattleActionEnd.Observe(h, AfterAction)) Kit.Warn($"{Tag} SOS conditions: no action-end hook");
            Harness.Register("sos", _ => $"sos: {Fired} fired; last: {LastNote}; rules: {Rules.Count}",
                "sos: the SOS equipment casts the kit added (SnesSosConditions)");
        }

        static void AfterAction(BattleProgressATB atb, BattleUnitData unit, bool _)
        {
            if (Rules.Count == 0 || !On()) return;
            if (atb.Pointer != battle) { battle = atb.Pointer; spent.Clear(); }
            var bm = BattlePlugManager.Instance();
            var players = bm?.GetPlayerUnits();
            if (players == null) return;
            foreach (var p in players)
            {
                var c = p?.ownedCharacterData;
                if (c == null) continue;
                var conds = p.BattleUnitDataInfo?.GetConfirmedConditionType();
                if (conds == null) continue;
                int id = c.characterStatusId;
                if (conds.Contains(ConditionType.UnableFight)) { spent.Remove(id); continue; }   // C2/4603
                if (spent.Contains(id) || !conds.Contains(ConditionType.Dying)) continue;
                var adds = Worn(c);
                if (adds == null) continue;
                spent.Add(id);
                var cc = bm.BattleConditionController;
                foreach (var t in adds)
                {
                    if (t == ConditionType.Heist && conds.Contains(ConditionType.Slow))
                        cc.InterruptRemoveCondition(p, ConditionType.Slow);
                    cc.InterruptAddCondition(p, t);
                }
                Fired++;
                LastNote = $"{c.Name}: SOS {string.Join("+", adds)} at Near Fatal (SNES C2/0A4A)";
                Kit.Info($"{Tag} {LastNote}");
            }
        }

        static ConditionType[] Worn(Last.Data.User.OwnedCharacterData c)
        {
            var eq = c.EquipmentData;
            if (eq == null) return null;
            foreach (var it in eq.Values)
            {
                var armor = it?.Armor;
                if (armor != null && Rules.TryGetValue(armor.Id, out var adds)) return adds;
            }
            return null;
        }
    }
}
