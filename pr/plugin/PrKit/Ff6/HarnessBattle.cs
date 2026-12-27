using System;
using System.Collections.Generic;
using System.Linq;
using Il2CppInterop.Runtime.InteropTypes.Arrays;
using Last.Battle;
using Last.Data.Master;
using Last.Data.User;
using Last.Defaine;
using Last.Management;

namespace PrKit.Ff6
{
    // Battle probes over the harness for any FF6 mod (2026-11-25, first for a mod's unclear readme rows): a test sets a
    // battle up and has any fighter act, then reads the result, without menus. A plugin opts in with Register().
    //   units, stats, setstat, unithp, cond, act, partyheal, equip   the probes FF IV and V have too (PrKit.BattleProbes)
    //   finishfight [hp]               enemies at <hp> (1), the party revived, cured of what stops acting, HP full; enemy evasion 0
    //   endfight                       every enemy dies the game's way (the kit's AI host: SnesAiHost.KillAllForTest)
    //   giveespers [all|<content id>..]   magicite into the inventory (memory only; content type 9), e.g. to see
    //                                  a mod's Magicite list in a test
    //   menucast <party 0-3|cN> <ability> <party 0-3|cN|all>   cast a spell they know as the field menu does (teach it with storyteach)
    // Units: p<n> = the n-th party member (GetPlayerUnits order, dead ones included), e<n> = the n-th monster.
    public static class HarnessBattle
    {
        static double lastAiTimer = -1;   // aitimer's last reading
        static bool registered;

        public static void Register()
        {
            if (registered) return;
            registered = true;
            BattleProbes.Register();   // units, unithp, cond, act, partyheal, equip: the ones every game has
            Harness.Register("finishfight", FinishFight, "finishfight [hp]: a battle test's end: every enemy left at <hp> (1) and the party fit to finish them (KO and the statuses that stop a member acting removed, HP full)");
            Harness.Register("battlefocus", _ => $"battle focus: {Name(Last.UI.BattleUIManager.Instance?.GetSelectedTarget())}",
                "battlefocus: the player currently choosing a command");
            Harness.Register("battleitem", BattleItem, "battleitem open [command]|pick <content>|target <unit>: drive the native Item menu callbacks (open 14: Tools)");
            // the AI host's test kill (a mod's own AI fight tests may have the same): every enemy dies the game's way, so a scripted story
            // fight the kit's enemyhp 1 can't finish (an invincible part, a flee script) still ends (story_bosses.py)
            HarnessHits.Register();   // hits on: each hit's inputs in the log
            HarnessSwdTech.Register();   // swdtech <1-8>: a Bushido technique's charge against the mod's SNES
            Harness.Register("endfight", _ => SnesAiHost.KillAllForTest("endfight"), "endfight: every enemy left dies the game's way");
            Harness.Register("bodies", _ => SnesAiHost.BodiesForTest(), "bodies: each monster's sprite as drawn: renderers, fade, material alpha/dissolve/tint, position");
            Harness.Register("aitimer", _ =>
                             {
                                 double s = SnesAiHost.BattleTimerSeconds;
                                 if (s < 0) return "no AI fight";
                                 string since = lastAiTimer < 0 ? "first reading" : $"{s - lastAiTimer:+0.00;-0.00} s since the last reading";
                                 lastAiTimer = s;
                                 return $"ai battle timer {s:0.00} s = {(int)(s * 60.0988 / 16)} ticks ({since})";
                             },
                             "aitimer: the AI scripts' battle timer (FC 16 reads ticks / 2), seconds of battle time, and its change since the last aitimer");
            Harness.Register("giveespers", GiveEspers, "giveespers [all|<content id>..]: magicite into the inventory (memory only)");
            Harness.Register("menucast", MenuCast, "menucast <party 0-3|cN> <ability> <party 0-3|cN|all>: cast a known spell the way the field menu does; HP, MP and conditions before and after");
            Harness.Register("ticks", Ticks, "ticks [clear]: the kit's SNES status clock this run: Regen/Sap/Poison ticks per fighter (count, gaps in s)");
        }

        // the SNES status clock's record (SnesStatusTicks.Log, kept in test runs): per fighter and kind
        static string Ticks(string[] a)
        {
            if (a.Length > 0 && a[0] == "clear") { SnesStatusTicks.Log.Clear(); return "ticks cleared"; }
            if (!SnesStatusTicks.Active) return "error: the SNES status clock is off for this mod";
            var lines = new List<string>();
            foreach (var g in SnesStatusTicks.Log.Where(x => x.Kind == "Regen" || x.Kind == "Sap" || x.Kind == "Poison")
                                                 .GroupBy(x => (x.Slot, x.Kind)).OrderBy(g => g.Key.Slot))
            {
                var ts = g.Select(x => (double)x.Time).ToList();
                var gaps = ts.Zip(ts.Skip(1), (p, q) => q - p).ToList();
                string who = g.Key.Slot < SnesStatusClock.PartySlots ? "p" + g.Key.Slot : "e" + (g.Key.Slot - SnesStatusClock.PartySlots);
                lines.Add(gaps.Count == 0 ? $"{who} {g.Key.Kind} {ts.Count}"
                    : $"{who} {g.Key.Kind} {ts.Count}: mean {gaps.Average():0.000} s [{gaps.Min():0.000}-{gaps.Max():0.000}]");
            }
            // each fighter's clock (R/S/P = a Regen/Sap/Poison tick waiting for the game's update) and how many
            // updates of the game's Regen/Sap functions ran for it (none: the status has no running function)
            var clocks = new List<string>();
            for (int i = 0; i < SnesStatusClock.Fighters; i++)
            {
                var u = SnesStatusTicks.Slot(i);
                var c = SnesStatusTicks.Find(u);
                if (u == null || c == null) continue;
                string who = i < SnesStatusClock.PartySlots ? "p" + i : "e" + (i - SnesStatusClock.PartySlots);
                SnesStatusTicks.Updates.TryGetValue((u.Pointer, "Regen"), out int ru);
                SnesStatusTicks.Updates.TryGetValue((u.Pointer, "Sap"), out int su);
                clocks.Add($"{who} {SnesStatusTicks.Read(u)} due {(c.DueRegen ? "R" : "")}{(c.DueSap ? "S" : "")}{(c.DuePoison ? "P" : "")} updates R{ru} S{su}");
            }
            string clock = $"clock: battle time {SnesStatusTicks.BattleTime:0.0} s, steps {SnesStatusTicks.Steps}; " + string.Join("; ", clocks);
            return (lines.Count == 0 ? "no ticks yet" : string.Join(" | ", lines)) + " || " + clock;
        }

        internal static BattleUnitData Unit(string s) => BattleProbes.Unit(s);

        public static string Name(BattleUnitData u) => BattleProbes.Name(u);

        // finishfight [hp]: a sweep's judgment, after the monsters' own turns were tested: every enemy left at <hp> (1) and
        // the party able to finish them: KO'd members back up, the statuses that stop a member acting or aiming removed,
        // HP full. Monsters that confuse or KO the whole party (Confusion on all, the members then beat each other) left
        // the test fight running with nobody able to land the last hit.
        const int GiveUpAfter = 15;
        static IntPtr finishBattle;
        static int finishCalls;

        static string FinishFight(string[] a)
        {
            int hp = a.Length > 0 && int.TryParse(a[0], out int h) && h >= 1 ? h : 1;
            var bm = BattlePlugManager.Instance();
            var cc = bm?.BattleConditionController;
            if (bm == null || cc == null || !bm.IsBattle()) return "error: not in battle";
            int enemies = 0, fit = 0;
            var foes = bm.GetEnemyUnits();
            if (foes != null)
                foreach (var e in foes)
                {
                    var p = e?.BattleUnitDataInfo?.Parameter;
                    if (p == null || p.CurrentHP <= 0) continue;
                    p.CurrentHP = Math.Min(hp, p.ConfirmedMaxHp());
                    // a monster that dodges every blow (evasion 255: its real-game answer is magic, which an auto party
                    // doesn't cast) still takes the last hit
                    if (p.BaseEvasionRate > 0) p.BaseEvasionRate = 0;
                    enemies++;
                }
            var party = bm.GetPlayerUnits();
            if (party != null)
                foreach (var u in party)
                {
                    if (Harness.MakeFit(cc, u)) fit++;
                }
            // the party had its chance (an auto party may only Defend, or the monsters keep confusing it): after
            // GiveUpAfter calls in one battle with enemies still up, they die the game's way (the endfight path)
            IntPtr key = foes != null && foes.Length > 0 && foes[0] != null ? foes[0].Pointer : IntPtr.Zero;
            if (key != finishBattle) { finishBattle = key; finishCalls = 0; }
            if (enemies > 0 && ++finishCalls > GiveUpAfter)
                return $"finishfight: the party landed no last hit in {GiveUpAfter} calls: " + SnesAiHost.KillAllForTest("finishfight");
            return $"finishfight: {enemies} enemies at {hp} HP, {fit} party members made fit to fight";
        }

        const int MagiciteType = 9;   // content.csv type_id of the 27 espers

        static string GiveEspers(string[] a)
        {
            var udm = UserDataManager.Instance();
            var mm = MasterManager.Instance;
            if (udm?.OwnedMagicStoneList == null || mm == null) return "error: load a save first";
            var want = new HashSet<int>();
            foreach (var s in a) if (int.TryParse(s, out int id)) want.Add(id);
            var items = new OwnedItemClient();
            int n = 0;
            foreach (var ct in mm.GetList<Content>().Values)
            {
                if (ct == null || ct.TypeId != MagiciteType || (want.Count > 0 && !want.Contains(ct.Id))) continue;
                if (udm.OwnedMagicStoneList.Contains(ct.Id)) continue;
                items.AddMagicStone(ct.Id);
                if (!udm.OwnedMagicStoneList.Contains(ct.Id)) udm.OwnedMagicStoneList.Add(ct.Id);
                n++;
            }
            return $"giveespers: {n} added, {udm.OwnedMagicStoneList.Count} owned";
        }

        static OwnedCharacterData Member(string who) => BattleProbes.Member(who);

        static string MenuCast(string[] a)
        {
            if (a.Length < 3 || !int.TryParse(a[1], out int ability)) return "error: menucast <party 0-3|cN> <ability> <party 0-3|cN|all>";
            var by = Member(a[0]);
            var on = (a[2] == "all" ? new[] { "0", "1", "2", "3" } : new[] { a[2] }).Select(Member).Where(m => m != null).ToList();
            if (by == null || on.Count == 0) return $"error: no character {(by == null ? a[0] : a[2])}";
            var client = new OwnedCharacterClient();
            bool all = on.Count > 1;
            string before = State(by, on);
            bool can = on.Any(m => client.IsUseAbility(ability, by.Id, m.Id, all));
            bool cast = can && client.UseAbilityByValue(by.Id, ability, new Il2CppStructArray<int>(on.Select(m => m.Id).ToArray()), all);
            return $"menucast: {by.Name} casts ability {ability} on {string.Join(", ", on.Select(m => m.Name))}: usable {can}, cast {cast}; " +
                   $"before {before}; after {State(by, on)}";

            static string State(OwnedCharacterData by, IEnumerable<OwnedCharacterData> on)
            {
                var text = new List<string> { $"MP {by.Parameter?.CurrentMP}" };
                foreach (var m in on)
                {
                    var names = new List<string>();
                    var list = m.Parameter?.CurrentConditionList;
                    if (list != null) foreach (var c in list) if (c != null) names.Add(((ConditionType)c.ConditionType).ToString());
                    text.Add($"{m.Name} HP {m.Parameter?.CurrentHP} [{string.Join(" ", names)}]");
                }
                return string.Join(", ", text);
            }
        }

        static string BattleItem(string[] args)
        {
            var menu = Last.UI.BattleUIManager.Instance;
            var controller = menu?.controller?.TryCast<Last.UI.KeyInput.BattleMenuController>()?.infomationController;
            if (controller == null || menu.GetSelectedTarget() == null)
                return "error: the keyboard battle command menu has no actor";
            if (args.Length >= 1 && args.Length <= 2 && args[0] == "open")
            {
                // Item (3) by default; another item-list command by id (Tools 14, Throw)
                int id = 3;
                if (args.Length == 2 && !int.TryParse(args[1], out id)) return "error: battleitem open [command id]";
                var command = MasterManager.Instance.GetData<Command>(id);
                if (command == null) return $"error: no command {id}";
                // the list reads the command picked in the command menu (Tools' list needs it)
                var picked = controller.commandSelectController;
                if (picked != null) picked.SelectedCommand = command;
                controller.OnCommandSelect(command);
                return $"battleitem: opened command {id}";
            }
            if (args.Length == 2 && args[0] == "pick" && int.TryParse(args[1], out int content))
            {
                var items = controller.itemSelectController;
                var item = items?.dataList?.ToArray().FirstOrDefault(row => row?.ContentId == content);
                if (items?.OnSelected == null || item == null || items.selectedBattlePlayerData == null ||
                    !items.IsSelectableItem(items.selectedBattlePlayerData.BattleUnitDataInfo.Parameter, item))
                    return $"error: item {content} cannot be selected";
                // as the menu's own confirm: the target selection takes its item from this list
                var chosen = new Il2CppSystem.Collections.Generic.List<Last.Data.User.OwnedItemData>();
                chosen.Add(item);
                items.SelectedItemDataList = chosen;
                items.OnSelected.Invoke(item);
                return $"battleitem: selected content {content}";
            }
            if (args.Length == 2 && args[0] == "target")
            {
                var actor = Unit(args[1]);
                var target = controller.targetSelectController;
                // a consumable aims as the item it is; a piece of equipment that casts aims as its spell
                if (actor == null || target?.OnTargetSelect == null || (target.TargetItem == null && target.TargetAbility == null))
                    return $"error: no active item target selection (item {target?.TargetItem?.ContentId ?? 0}, spell {target?.TargetAbility?.Id ?? 0}, " +
                           $"{(target?.OnTargetSelect == null ? "nothing" : "an act")} waiting for a target)";
                var list = new Il2CppSystem.Collections.Generic.List<BattleUnitData>();
                list.Add(actor);
                var type = actor.TryCast<BattlePlayerData>() != null
                    ? BattleActData.TargetType.SingleMember : BattleActData.TargetType.SingleEnemy;
                target.OnTargetSelect.Invoke(list.Cast<Il2CppSystem.Collections.Generic.IEnumerable<BattleUnitData>>(), type);
                return $"battleitem: item target {Name(actor)}";
            }
            return "error: battleitem open|pick <content>|target <unit>";
        }
    }
}
