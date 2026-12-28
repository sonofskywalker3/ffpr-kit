#if FF4_BUILD || FF5_BUILD || FF6_BUILD
using System;
using System.Collections.Generic;
using System.Linq;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using Last.Battle;
using Last.Data;
using Last.Data.Master;
using Last.Data.User;
using Last.Defaine;
using Last.Management;

namespace PrKit
{
    // Battle probes over the harness, for FF IV, V and VI: a test sets a battle up and has any fighter act, then reads the
    // result, without menus. FF IV and V have them in every test run; an FF VI plugin opts in (Ff6.HarnessBattle.Register,
    // which adds that game's own).
    //   units                          every fighter: p0-pN / e0-eN, name, HP/MaxHP, MP, conditions
    //   stats <unit>                   a fighter's numbers as the battle's formulas read them (equipment included)
    //   setstat <unit> <name> <value>  write one of them into the fighter's base value for this battle (names as `stats` prints)
    //   unithp <unit> <hp> [mp]        set HP (and MP); 0 HP alone doesn't KO (use cond <unit> +UnableFight)
    //   cond <unit> +<type>|-<type>    add or remove a condition (ConditionType name or number) through the
    //                                  battle's own BattleConditionController (InterruptAdd/RemoveCondition)
    //   act <unit> <command> <ability> <target>   queue an act: a PR command id, a PR ability id (0: the command's
    //                                  own AbilityId, or item:CONTENT), a target unit or allp / alle. A party member's act goes
    //                                  as an interrupting one (in FF V and VI marked as a counter), a monster's as a Normal act:
    //                                  a party member's Normal act never landed there.
    //   partyheal                      the party back to full HP, KO and Petrify removed
    //   equip <party 0-4|cN> <content id> [equip slot 1-6]   wear an item (given first if needed; memory only)
    // Units: p<n> = the n-th party member (GetPlayerUnits order, dead ones included), e<n> = the n-th monster,
    // c<n> = the member with that character status id, wherever the formation puts them.
    public static class BattleProbes
    {
        static bool registered;

        public static void Register()
        {
            if (registered) return;
            registered = true;
            Harness.Register("units", _ => Units(), "units: every fighter in the battle (p0.. party, e0.. monsters): HP, MP, conditions");
            Harness.Register("stats", Stats, "stats <unit>: a fighter's numbers as the battle's formulas read them");
            Harness.Register("setstat", SetStat, "setstat <unit> <name> <value>: write a fighter's number for this battle (names as stats prints them)");
            Harness.Register("unithp", UnitHp, "unithp <unit> <hp> [mp]: set a fighter's HP (and MP); units p0.. / e0..");
            Harness.Register("cond", Cond, "cond <unit> +<ConditionType>|-<ConditionType>: add or remove a condition (name or number)");
            Harness.Register("act", Act, "act <unit> <command> <ability|0|item:CONTENT> <unit|allp|alle> [turn] [while-active] [confirm|normal|chosen] [left]: queue an act (left: a Fight's strike with the left hand)");
            Harness.Register("partyheal", _ => PartyHeal(), "partyheal: every party member back to full HP, KO and Petrify removed (a long idle test fight the monsters would otherwise end)");
            Harness.Register("equip", Equip, "equip <party 0-4|cN> <content id> [equip slot 1-6, default 5 (relic 1)]: give the item if needed and equip it (memory only)");
        }

        internal static List<BattleUnitData> Players()
        {
            var l = new List<BattleUnitData>();
            var b = BattlePlugManager.Instance();
            if (b == null || !b.IsBattle()) return l;
            foreach (var u in b.GetPlayerUnits()) if (u != null) l.Add(u);
            return l;
        }

        internal static List<BattleUnitData> Enemies()
        {
            var l = new List<BattleUnitData>();
            var b = BattlePlugManager.Instance();
            if (b == null || !b.IsBattle()) return l;
            foreach (var u in b.GetEnemyUnits()) if (u != null) l.Add(u);
            return l;
        }

        internal static BattleUnitData Unit(string s)
        {
            if (string.IsNullOrEmpty(s) || s.Length < 2 || !int.TryParse(s.Substring(1), out int i)) return null;
            if (s[0] == 'c') return Players().Find(u => u.TryCast<BattlePlayerData>()?.ownedCharacterData?.characterStatusId == i);
            var l = s[0] == 'p' ? Players() : s[0] == 'e' ? Enemies() : null;
            return l != null && i >= 0 && i < l.Count ? l[i] : null;
        }

        public static string Name(BattleUnitData u)
        {
            try
            {
                var p = u?.TryCast<BattlePlayerData>();
                if (p != null) return p.ownedCharacterData?.Name ?? "?";
                var e = u?.TryCast<BattleEnemyData>();
                var id = e?.GetMonster()?.Id;
                return id != null ? "monster " + id : "?";
            }
            catch { return "?"; }
        }

        internal static Il2CppSystem.Collections.Generic.List<ConditionType> Conditions(BattleUnitData u) =>
#if FF6_BUILD
            u?.BattleUnitDataInfo?.GetConfirmedConditionType();
#else
            u?.BattleUnitDataInfo?.GetConditionType();
#endif

        internal static string Describe(string tag, BattleUnitData u)
        {
            var p = u?.BattleUnitDataInfo?.Parameter;
            if (p == null) return tag + " ?";
            var conds = Conditions(u);
            var names = new List<string>();
            if (conds != null) foreach (var c in conds) names.Add(c.ToString());
            return $"{tag} {Name(u)} HP {p.CurrentHP}/{p.ConfirmedMaxHp()} MP {p.CurrentMP} [{string.Join(" ", names)}]";
        }

        static string Units()
        {
            var ps = Players();
            if (ps.Count == 0) return "error: not in battle";
            var lines = ps.Select((u, i) => Describe("p" + i, u)).ToList();
            lines.AddRange(Enemies().Select((u, i) => Describe("e" + i, u)));
            return string.Join(" | ", lines);
        }

        static string Stats(string[] a)
        {
            var u = a.Length > 0 ? Unit(a[0]) : null;
            CharacterParameterBase p = u?.BattleUnitDataInfo?.Parameter;
            string who = u == null ? null : Describe(a[0], u);
            if (p == null && a.Length > 0 && Member(a[0]) is OwnedCharacterData m) (p, who) = (m.Parameter, $"{a[0]} {m.Name}, no battle");
            if (p == null) return "error: stats <unit>";
            return $"{who}: {string.Join(", ", FighterStats.Names.Where(FighterStats.Has).Select(n => $"{n} {FighterStats.Get(p, n)}"))}";
        }

        static string SetStat(string[] a)
        {
            var p = a.Length > 2 ? Unit(a[0])?.BattleUnitDataInfo?.Parameter : null;
            if (p == null || !int.TryParse(a[2], out int value)) return "error: setstat <unit> <name> <value>";
            if (!FighterStats.CanSet(a[1])) return $"error: no number {a[1]}";
            int before = FighterStats.Get(p, a[1]);
            return $"setstat {a[0]} {a[1]}: {before} -> {FighterStats.Set(p, a[1], value)}";
        }

        static string UnitHp(string[] a)
        {
            var u = a.Length > 1 ? Unit(a[0]) : null;
            if (u == null || !int.TryParse(a[1], out int hp)) return "error: unithp <unit> <hp> [mp]";
            var p = u.BattleUnitDataInfo.Parameter;
            // past a fighter's max (a test monster kept alive): the max goes up with it
            if (hp > p.ConfirmedMaxHp()) p.BaseMaxHp = Math.Max(p.BaseMaxHp, hp);
            p.CurrentHP = hp;
            if (a.Length > 2 && int.TryParse(a[2], out int mp))
            {
                if (mp > p.ConfirmedMaxMp()) p.BaseMaxMp = Math.Max(p.BaseMaxMp, mp);
                p.CurrentMP = mp;
            }
            return Describe(a[0], u);
        }

        // a long idle test fight (nobody acts, the monsters' turns are what's tested): the party kept standing
        static string PartyHeal()
        {
            var cc = BattlePlugManager.Instance()?.BattleConditionController;
            if (cc == null) return "error: no battle";
            int n = 0;
            foreach (var u in Players())
            {
                var p = u?.BattleUnitDataInfo?.Parameter;
                if (p == null) continue;
                bool fixedOne = false;
                var has = new HashSet<ConditionType>();
                if (p.CurrentConditionList != null) foreach (var c in p.CurrentConditionList) if (c != null) has.Add((ConditionType)c.ConditionType);
                foreach (var t in new[] { ConditionType.UnableFight, ConditionType.Mineralization })
                    if (has.Contains(t)) { cc.InterruptRemoveCondition(u, t); fixedOne = true; }
                if (p.CurrentHP < p.ConfirmedMaxHp()) { p.CurrentHP = p.ConfirmedMaxHp(); fixedOne = true; }
                if (fixedOne) n++;
            }
            return $"partyheal: {n} healed";
        }

        static bool HasCondition(BattleUnitData u, ConditionType t)
        {
            var conds = Conditions(u);
            if (conds != null) foreach (var c in conds) if (c == t) return true;
            return false;
        }

        static bool ParseCondition(string s, out ConditionType t)
        {
            if (int.TryParse(s, out int n)) { t = (ConditionType)n; return true; }
            return Enum.TryParse(s, true, out t);
        }

        static string Cond(string[] a)
        {
            var u = a.Length > 1 ? Unit(a[0]) : null;
            if (u == null || a[1].Length < 2 || (a[1][0] != '+' && a[1][0] != '-') || !ParseCondition(a[1].Substring(1), out var t))
                return "error: cond <unit> +<ConditionType>|-<ConditionType>";
            var cc = BattlePlugManager.Instance()?.BattleConditionController;
            if (cc == null) return "error: no condition controller";
            if (a[1][0] == '+') cc.InterruptAddCondition(u, t);
            // the engine's removal looks the condition up and throws when the unit doesn't have it
            else if (HasCondition(u, t)) cc.InterruptRemoveCondition(u, t);
            return Describe(a[0], u);
        }

        // a character by place in the party (from 0) or by status id (cN)
        internal static OwnedCharacterData Member(string who)
        {
            var udm = UserDataManager.Instance();
            if (udm?.OwnedCharacterList == null) return null;
            int charId = -1;
            if (who.StartsWith("c") && int.TryParse(who.Substring(1), out int status))
            {
                foreach (var o in udm.OwnedCharacterList) if (o != null && o.characterStatusId == status) return o;
            }
            else if (int.TryParse(who, out int idx))
            {
#if FF6_BUILD
                var party = udm.GetPartyMemberData();
                if (party != null && idx >= 0 && idx < party.Count && party[idx] != null) charId = party[idx].Id;
#else
                var party = udm.GetCorpsListClone();
                if (party != null && idx >= 0 && idx < party.Count && party[idx] != null) charId = party[idx].CharacterId;
#endif
            }
            foreach (var o in udm.OwnedCharacterList) if (o != null && o.Id == charId) return o;
            return null;
        }

        // equip <party index | cN (character status id N)> <content id> [equip slot 1-6]: a test wears an item (a
        // relic's worn statuses, say) without the menus. Gives it first if the inventory has none. The equip menu's own
        // path (SetEquip), then UpdateEquipParameter, which rebuilds the parameter's Equip* lists (a plain EquipmentData
        // write leaves them empty). Memory only, like every test change.
        static string Equip(string[] a)
        {
            if (a.Length < 2 || !int.TryParse(a[1], out int content)) return "error: equip <party 0-4|cN> <content id> [equip slot 1-6]";
            int es = a.Length > 2 && int.TryParse(a[2], out int e) && e >= 1 && e <= 6 ? e : 5;
            var udm = UserDataManager.Instance();
            if (udm?.OwnedCharacterList == null) return "error: load a save first";
            var m = Member(a[0]);
            if (m == null) return $"error: no character {a[0]}";
            var item = udm.SearchOwnedItem(content);
            if (item == null) { new OwnedItemClient().AddOwnedItem(content, 1); item = udm.SearchOwnedItem(content); }
            if (item == null) return $"error: content {content} not in the inventory after giving it";
            var key = (EquipSlotType)es;
            var hand = es == 1 ? EquipSlotType.Slot2 : EquipSlotType.Slot1;
            bool Holds() => m.EquipmentData != null && m.EquipmentData.ContainsKey(hand) && m.EquipmentData[hand]?.Weapon is { TypeId: not 2 };   // (2: bare)
            bool two = es <= 2 && Holds();
#if FF6_BUILD
            new OwnedCharacterClient().SetEquip(m.Id, key, item, false, false);
#else
            new OwnedCharacterClient().SetEquip(m.Id, key, item);
#endif
            m.UpdateEquipParameter();
            var eq = m.EquipmentData;
            // (SetEquip takes the first weapon off when a second goes in, unless the character may hold two)
#if FF6_BUILD
            string emptied = two && !Holds() ? "; the OTHER hand is empty now: two weapons need a Genji Glove (equip <who> 308 5) first" : "";
#else
            string emptied = two && !Holds() ? "; the OTHER hand is empty now" : "";
#endif
            bool worn = eq != null && eq.ContainsKey(key) && eq[key] != null && eq[key].ContentId == content;
            return $"equip: {m.Name} (status {m.characterStatusId}) {(worn ? "wears" : "did NOT get")} content {content} in equip slot {es}{emptied}";
        }

        static string Act(string[] a)
        {
            const string usage = "error: act <unit> <command> <ability|0|item:CONTENT> <unit|allp|alle> [turn] [while-active] [confirm|normal|chosen] [left]";
            if (a.Length < 4 || !int.TryParse(a[1], out int command)) return usage;
            bool useItem = a[2].StartsWith("item:", StringComparison.OrdinalIgnoreCase);
            if (!int.TryParse(a[2].AsSpan(useItem ? 5 : 0), out int selection)) return usage;
            var who = Unit(a[0]);
            var targets = a[3] == "allp" ? Players() : a[3] == "alle" ? Enemies() : new List<BattleUnitData> { Unit(a[3]) };
            if (a.Skip(4).Contains("while-active") &&
                (who?.BattleUnitDataInfo?.Parameter?.CurrentHP is not > 0 ||
                 !targets.Any(t => t?.BattleUnitDataInfo?.Parameter?.CurrentHP > 0)))
                return "act: attacker or target no longer active";
            if (who == null || targets.Count == 0 || targets.Any(t => t == null)) return "error: no such unit";
            var bm = BattlePlugManager.Instance();
            var mm = MasterManager.Instance;
            var cmd = mm?.GetData<Command>(command);
            if (bm == null || cmd == null) return $"error: no command {command}";
            var arr = new Il2CppReferenceArray<BattleUnitData>(targets.Count);
            for (int i = 0; i < targets.Count; i++) arr[i] = targets[i];
            bool party = who.TryCast<BattlePlayerData>() != null;
            var menu = Last.UI.BattleUIManager.Instance;
            bool confirm = a.Skip(4).Contains("confirm");
            if (confirm && (!party || menu?.GetSelectedTarget()?.Pointer != who.Pointer))
                return "error: confirm requires the actor's battle command menu";
            bool foes = party != (targets[0].TryCast<BattlePlayerData>() != null);
            var tt = targets.Count > 1 ? (foes ? BattleActData.TargetType.AllEnemy : BattleActData.TargetType.AllMember)
                                       : (foes ? BattleActData.TargetType.SingleEnemy : BattleActData.TargetType.SingleMember);
            // "normal": in the queue the menu's acts go to (a pair's skill and the like refuse to follow an interrupting act)
            // "chosen": handed on as the battle menu does it, with what only a choice starts: the partner of a pair's skill
            // joins in (PairConditionFunction.ActDecisionUpdate), the casting time runs, the item leaves the bag
            bool chosen = party && a.Skip(4).Contains("chosen");
            var actType = party && !confirm && !chosen && !a.Skip(4).Contains("normal") ? BattleActData.ActType.Interrupt : BattleActData.ActType.Normal;
            BattleActData act;
            string action;
            if (useItem)
            {
                var inventory = UserDataManager.Instance();
                var item = confirm
                    ? inventory?.GetOwnedItemsClone()?.ToArray().FirstOrDefault(row => row?.ContentId == selection)
                    : inventory?.SearchOwnedItem(selection);
                if (item == null) return $"error: no owned item {selection}";
                var items = new Il2CppSystem.Collections.Generic.List<OwnedItemData>();
                items.Add(item);
                Il2CppSystem.Collections.Generic.List<Ability> abilities = null;
                if (cmd.AbilityId > 0)
                {
                    var commandAbility = mm.GetData<Ability>(cmd.AbilityId);
                    if (commandAbility == null) return $"error: no command ability {cmd.AbilityId}";
                    abilities = new Il2CppSystem.Collections.Generic.List<Ability>();
                    abilities.Add(commandAbility);
                }
                act = new BattleActData(who, arr, cmd, abilities, items, actType, tt, BattleActData.UseType.Item);
                int level = who.BattleUnitDataInfo?.Parameter?.ConfirmedLevel() ?? 0;
                action = item.Weapon == null ? $"item {selection}" : $"item {selection} (level {level}, weapon attack {item.Weapon.Attack})";
            }
            else
            {
                var ab = mm.GetData<Ability>(selection > 0 ? selection : cmd.AbilityId);
                if (ab == null) return $"error: no ability {selection}";
                var abilities = new Il2CppSystem.Collections.Generic.List<Ability>();
                abilities.Add(ab);
                bool left = a.Skip(4).Contains("left");
                var arm = left ? BattleActData.ArmType.Left : BattleActData.ArmType.Right;
#if FF6_BUILD
                act = new BattleActData(who, arr, cmd, abilities, actType, tt,
                    arm, (BattleActData.ActAbilityType)0, 1, false);
#else
                act = new BattleActData(who, arr, cmd, abilities, actType, tt, arm);
#endif
                action = $"ability {ab.Id}{(left ? " (left hand)" : "")}";
            }
            // "turn": not marked as a counter, so the target's counter conditions see it as a hit of a turn (a hit by
            // a counterattack matches none on the SNES: the AI host's CounterRules; a mod's Soul Train "if hit by Suplex")
            bool turn = a.Length > 4 && a[4] == "turn";
#if !FF4_BUILD
            act.isCounter = party && !turn && !confirm && !chosen;
#endif
            if (confirm)
            {
                var selected = new Il2CppSystem.Collections.Generic.List<BattleActData>();
                selected.Add(act);
                menu.OnCommandSelected(selected);
            }
            else if (chosen) new BattlePlayController().ActDecisionDelegate(act);   // the controller has no state of its own
            else bm.BattleActExection.SetBattleActData(act);
            return $"queued: {Name(who)} command {command} {action} on {string.Join(", ", targets.Select(Name))}{(turn ? " (a turn's act)" : "")}";
        }
    }
}
#endif
