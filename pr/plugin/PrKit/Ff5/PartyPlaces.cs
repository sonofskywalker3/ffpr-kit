#if PRKIT_PORTS   // the SNES port hosts' parts (FF IV-VI builds: PrKit.props)
using System;
using System.Collections.Generic;
using System.Linq;
using HarmonyLib;
using Last.Data.User;
using Last.Defaine.User;
using Last.Management;
using Last.Map;
using Corps = Last.Interpreter.Instructions.External.Corps;
using Character = Last.Interpreter.Instructions.External.Character;
using Native = Last.Interpreter.Instructions.SystemCall.Current;

namespace PrKit.Ff5
{
    // SysCall "KIT:member +ID" / "KIT:member -ID" (character status ids): the SNES's party command (event command B7) as the
    // SNES does it. There the party is four records, and joining or leaving only marks one present or absent, so:
    //   - Galuf and Krile are ONE record. "Krile joins" turns Galuf's into hers, with his level, jobs, abilities, gear, HP and
    //     place; from then on either name means her. The remaster has two characters: its own scenes take Galuf out first and
    //     let her join later. A mod may do it in one command with a full party, where the remaster gives a newcomer no place.
    //   - who comes back takes the place they left (the remaster's joins fill the first empty one);
    //   - nobody is healed or cured (the remaster's joins and departures do both);
    //   - whoever walks for the party (the player picks them) can be the one who leaves: the first one there stands in until
    //     they are back;
    //   - joining when present and leaving when absent do nothing (the remaster throws for somebody it never met).
    public static class PartyPlaces
    {
        public const string Command = "KIT:member";
        const int Galuf = 3, Krile = 5;

        // The place each one left, for the way back; who walked for the party until they left, and who stands in for them
        // (0: nobody). Kept beside the save: a game can be saved in between.
        static readonly Dictionary<int, int> left = new();
        static int walked, standIn;

        public static void Enable(Harmony h)
        {
            if (!Game.Require(PrGame.FF5)) return;
            HarnessFixture.Arranging = Arranging;
            SysCalls.Register(h, Command, (args, _) => { Kit.Info("[kit] " + Run(args)); return 0; });
            SaveSidecars.Add(h, "party", () => Events.SnesEventRunner.State == null ? null : Write(), Read, Fresh);
        }

        static string Write() => string.Join(" ", new[] { walked, standIn }.Concat(left.SelectMany(p => new[] { p.Key, p.Value })));

        static void Read(string text)
        {
            Fresh();
            var n = (text ?? "").Split(' ', StringSplitOptions.RemoveEmptyEntries).Select(x => int.TryParse(x, out int v) ? v : 0).ToArray();
            if (n.Length < 2) return;
            (walked, standIn) = (n[0], n[1]);
            for (int i = 2; i + 1 < n.Length; i += 2) left[n[i]] = n[i + 1];
        }

        static void Fresh() { left.Clear(); walked = standIn = 0; }

        static string Run(string[] args)
        {
            if (args.Length != 1 || args[0].Length < 2 || !int.TryParse(args[0].Substring(1), out int who)) return Command + ": +ID or -ID";
            // a game saved with an earlier port can have both of them there, on somebody else's place
            var places = PartyRecords.Places();
            if (places.Contains(Galuf) && places.Contains(Krile)) Native.SecededCharacter(Galuf, false);
            places = PartyRecords.Places();
            string did = args[0][0] == '+' ? Join(who) : Leave(who);
            did += Walk(places, PartyRecords.Places());
            return $"{Command} {args[0]}: {did}; party {string.Join(",", PartyRecords.Places())}";
        }

        // The remaster keeps who walks for the party by their place, and wants somebody there when a script ends: with that
        // place empty it throws, and its interpreter counts as busy from then on and takes no script again.
        static string Walk(List<int> before, List<int> now)
        {
            if (SaveMapManager.Instance?.SaveData is not { } map) return "";
            int at = map.PlayableCharacterCorpsId;
            int At(List<int> places) => at >= 0 && at < places.Count ? places[at] : 0;
            int was = At(before);
            if (was != 0 && was != standIn) walked = was;           // the player's own pick
            int next = now.Find(who => who != 0 && Same(who, walked));
            if (next == 0) next = At(now);
            if (next == 0) next = now.Find(who => who != 0);
            if (next == 0) return "";                               // everybody left: whoever comes next
            standIn = Same(next, walked) ? 0 : next;
            if (next == was && next == At(now)) return "";
            Native.ChangePlayableCharacterCommon(next);
            return $", {next} walks";
        }

        static bool Same(int a, int b) => a == b || (a is Galuf or Krile && b is Galuf or Krile);

        static OwnedCharacterData Record(int who) => PartyRecords.Of(who);

        // Which of Galuf and Krile the shared record is now: the one with the party, else the one who was with it last (the
        // other's experience stands still)
        static int Holder(List<int> places)
        {
            if (places.Contains(Galuf)) return Galuf;
            if (places.Contains(Krile)) return Krile;
            return Record(Krile) is { } k && k.CurrentExp >= (Record(Galuf)?.CurrentExp ?? 0) ? Krile : Galuf;
        }

        internal static string Join(int who)
        {
            var places = PartyRecords.Places();
            if (who is Galuf or Krile)
            {
                int holder = Holder(places);
                if (who == Krile && holder == Galuf) return TakeOver(places);
                who = holder;
            }
            if (places.Contains(who)) return $"{who} is here";
            return Enter(who, left.TryGetValue(who, out int at) ? at : -1) ? $"{who} joins" : $"{who} finds no place";
        }

        internal static string Leave(int who)
        {
            var places = PartyRecords.Places();
            if (who is Galuf or Krile) who = Holder(places);
            int at = places.IndexOf(who);
            if (at < 0) return $"{who} isn't here";
            left[who] = at;
            Native.SecededCharacter(who, false);
            return $"{who} leaves";
        }

        // in a free place: the one asked for, else the first
        static bool Enter(int who, int at)
        {
            var places = PartyRecords.Places();
            if (at < 0 || at >= places.Count || places[at] != 0) at = places.IndexOf(0);
            if (at < 0) return false;
            Native.JoinCharacter(who, at, Native.GetCorpsId(who), Record(who) == null, true);
            return true;
        }

        // Krile with everything of Galuf's: the remaster's own call for it, which wants him gone and her unknown
        static string TakeOver(List<int> places)
        {
            Corps.UnlockCharacter(Galuf);
            int at = places.IndexOf(Galuf);
            var row = Native.GetCorpsId(Galuf);
            if (at >= 0)
            {
                Native.SecededCharacter(Galuf, false);
                row = Native.GetCorpsId(Galuf);        // (the row he stood in, noted as he left)
            }
            Forget(Krile);
            Native.TakeOverStatusToKrile();
            Native.JoinCharacter(Krile, at >= 0 ? at : Math.Max(0, PartyRecords.Places().IndexOf(0)), row, true, true);
            if (Record(Galuf) is not { Parameter: { } his } galuf || Record(Krile) is not { Parameter: { } hers } krile) return "Krile joins";
            krile.OwnedMonsterId = galuf.OwnedMonsterId;
            hers.CurrentHP = Math.Min(his.CurrentHP, hers.ConfirmedMaxHp());
            hers.CurrentMP = Math.Min(his.CurrentMP, hers.ConfirmedMaxMp());
            if (his.CurrentConditionList != null)
                foreach (var c in his.CurrentConditionList.ToArray())
                    if (c != null) Character.AddCondition(krile.Id, c.ConditionType);
            return at >= 0 ? "Krile takes Galuf's place" : "Krile joins in Galuf's stead";
        }

        // somebody the party never met again (a record from before: her abilities would add up with his)
        internal static void Forget(int who)
        {
            if (Record(who) is { } r) UserDataManager.Instance().OwnedCharacterList.Remove(r);
        }

        // Harness: before a test case's party is put together. Krile comes as in play, in Galuf's stead, and with Galuf in it
        // the party has never met her.
        static void Arranging(IReadOnlyList<int> want)
        {
            Fresh();
            if (want.Contains(Galuf) && Record(Krile) != null)
            {
                if (PartyRecords.Places().Contains(Krile)) Native.SecededCharacter(Krile, true);
                Forget(Krile);
            }
            if (want.Contains(Krile) && Holder(PartyRecords.Places()) == Galuf) TakeOver(PartyRecords.Places());
        }
    }
}
#endif
