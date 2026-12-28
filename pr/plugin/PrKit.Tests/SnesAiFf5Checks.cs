using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using PrKit.Ai;
using PrKit.Ff5;

// PrKit/Ff5/SnesAiFf5.cs: FF V's monster scripts on the kit's AI host.
static class SnesAiFf5Checks
{
    // ---- against the ROM's own code: tools/romjudge/ai_ff5.py wrote the battles and what the ROM did in each --------------
    const int Tries = 200;      // the dialect's own rolls of a battle
    const double Often = 0.45;  // of them: what the ROM's own rolls show too, when it had enough (Enough of its sixteen)
    const int Enough = 12;

    sealed class Case { public SnesAiBattle Battle; public SnesAiUnit Self; public SnesAiHit Hit; }

    static int[] Ints(JsonElement e) => e.EnumerateArray().Select(x => x.GetInt32()).ToArray();

    static Case Make(SnesAiFf5 d, JsonElement c, Dictionary<int, int> status)
    {
        var b = new SnesAiBattle { Party = c.GetProperty("formation").GetInt32(), Rng = new Random(1) };
        SnesAiUnit self = null;
        foreach (var u in c.GetProperty("units").EnumerateArray())
        {
            bool party = u.TryGetProperty("person", out var person);
            var bits = Ints(u.GetProperty("status"));
            var x = new SnesAiUnit
            {
                Party = party, Slot = u.GetProperty("slot").GetInt32(), PrId = 1 + (party ? person : u.GetProperty("monster")).GetInt32(),
                Hp = u.GetProperty("hp").GetInt32(), MaxHp = u.GetProperty("max").GetInt32(), Present = true, Alive = u.GetProperty("alive").GetBoolean(),
                BackRow = party && u.GetProperty("back").GetBoolean(),
            };
            foreach (var (bit, condition) in status)
                if (bit >= 0 && (bits[bit / 8] >> (bit % 8) & 1) != 0) x.Conditions.Add(condition);
            if (u.GetProperty("jump").GetBoolean()) x.Conditions.Add(status[-1]);
            b.Units.Add(x);
            if (!party && x.Slot == c.GetProperty("self").GetInt32()) self = x;
        }
        d.Start(b);
        Ints(c.GetProperty("vars")).Select(v => (byte)v).ToArray().CopyTo(SnesAiFf5.S(b).Vars, 0);
        Ints(c.GetProperty("flags")).Select(v => (byte)v).ToArray().CopyTo(SnesAiFf5.S(b).Flags, 0);
        var made = new Case { Battle = b, Self = self };
        if (c.TryGetProperty("hit", out var h))
            made.Hit = new SnesAiHit
            {
                Command = h.GetProperty("command").GetInt32(), Ability = h.GetProperty("attack").GetInt32(), Item = h.GetProperty("item").GetInt32(),
                Damaged = h.GetProperty("damaged").GetBoolean(),
                Elements = Enumerable.Range(0, 8).Select(k => 1 << k).Where(e => (h.GetProperty("elements").GetInt32() & e) != 0).ToArray(),
            };
        else
        {
            var m = SnesAiFf5.M(b, self);
            m.Set = c.GetProperty("set").GetInt32();
            m.At = c.GetProperty("at").GetInt32();
        }
        return made;
    }

    // an act as the ROM's two bytes of targets have it, the first member of a side in bit 7
    static string Act(int attack, int party, int monsters) => $"{attack:X2}>{party:X2}/{monsters:X2}";
    static string Act(SnesAiAct a) => Act(a.Ability - 1000, (a.Targets ?? new List<SnesAiUnit>()).Where(t => t.Party).Aggregate(0, (m, t) => m | 0x80 >> t.Slot),
                                          (a.Targets ?? new List<SnesAiUnit>()).Where(t => !t.Party).Aggregate(0, (m, t) => m | 0x80 >> t.Slot));

    // What the ROM's attack comes to once it is made (CheckRetarget): one at a fighter that can't be hit goes to any other of
    // its side (null here), one at a whole side reaches those who can.
    static string Made(JsonElement a, JsonElement c)
    {
        int party = 0, monsters = 0;
        foreach (var u in c.GetProperty("units").EnumerateArray())
        {
            var s = Ints(u.GetProperty("status"));
            if (!u.GetProperty("alive").GetBoolean() || (s[0] & 0xC0) != 0 || (s[3] & 0x81) != 0 || u.GetProperty("jump").GetBoolean()) continue;
            if (u.TryGetProperty("person", out _)) party |= 0x80 >> u.GetProperty("slot").GetInt32();
            else monsters |= 0x80 >> u.GetProperty("slot").GetInt32();
        }
        int p = a[1].GetInt32() & party, m = a[2].GetInt32() & monsters;
        return p == 0 && m == 0 && (party != 0 || a[1].GetInt32() == 0) && (monsters != 0 || a[2].GetInt32() == 0) ? null : Act(a[0].GetInt32(), p, m);
    }

    static string Turn(SnesAiFf5 d, JsonElement c, Dictionary<int, int> status)
    {
        var rom = c.GetProperty("rom").EnumerateArray().ToList();
        if (rom.Any(r => r.TryGetProperty("error", out _))) return "the ROM's turn has no end: " + rom.First(r => r.TryGetProperty("error", out _)).GetProperty("error");
        int length = rom[0].GetProperty("acts").GetArrayLength();
        var mine = new List<Dictionary<string, int>>();
        SnesAiPlan plan = null;
        for (int n = 0; n < Tries; n++)
        {
            var t = Make(d, c, status);
            t.Battle.Rng = new Random(n);
            plan = d.Turn(t.Battle, t.Self);
            if (n == 0)
            {
                var m = SnesAiFf5.M(t.Battle, t.Self);
                if (plan.Trace.Contains("no set holds")) return rom[0].GetProperty("set").GetInt32() >= 10 ? null : $"no set holds; the ROM: {rom[0].GetProperty("set")}";
                string At(int set, int at, IEnumerable<int> vars, IEnumerable<int> flags) => $"set {set} next {at} vars {string.Join(" ", vars)} flags {string.Join(" ", flags)}";
                string want = At(rom[0].GetProperty("set").GetInt32(), rom[0].GetProperty("next").GetInt32(), Ints(rom[0].GetProperty("vars")), Ints(rom[0].GetProperty("flags")));
                string got = At(m.Set, m.At, SnesAiFf5.S(t.Battle).Vars.Select(v => (int)v), SnesAiFf5.S(t.Battle).Flags.Select(v => (int)v));
                if (want != got) return $"{got}; the ROM: {want}";
            }
            var acts = plan.Acts.Where(a => a.Ability != 608).ToList();
            if (acts.Count != length) return $"{acts.Count} attacks; the ROM: {length}";
            for (int k = 0; k < acts.Count; k++)
            {
                if (mine.Count <= k) mine.Add(new Dictionary<string, int>());
                string a = Act(acts[k]);
                mine[k][a] = mine[k].GetValueOrDefault(a) + 1;
            }
        }
        for (int k = 0; k < length; k++)
        {
            var theirs = rom.Select(r => Made(r.GetProperty("acts")[k], c)).Where(a => a != null).ToList();
            var moved = rom.Select(r => r.GetProperty("acts")[k]).Where(a => Made(a, c) == null).Select(a => $"{a[0].GetInt32():X2}>").ToHashSet();
            var strange = theirs.Distinct().Where(a => !mine[k].ContainsKey(a)).ToList();
            var extra = mine[k].Where(p => theirs.Count >= Enough && p.Value > Tries * Often && !theirs.Contains(p.Key) && !moved.Contains(p.Key.Substring(0, 3))).Select(p => p.Key).ToList();
            if (strange.Count > 0 || extra.Count > 0)
                return $"attack {k}: {string.Join(" ", mine[k].Keys.OrderBy(x => x))}; the ROM: {string.Join(" ", theirs.Distinct().OrderBy(x => x))}";
        }
        return null;
    }

    static string Reaction(SnesAiFf5 d, JsonElement c, Dictionary<int, int> status)
    {
        var rom = c.GetProperty("rom")[0];
        if (rom.TryGetProperty("error", out var e)) return "the ROM's check has no end: " + e;
        var t = Make(d, c, status);
        var why = new List<string>();
        int got = d.Reacts(t.Battle, t.Self, t.Hit, why), want = rom.GetProperty("set").GetInt32();
        return got == want ? null : $"set {got}; the ROM: {want}";
    }

    public static int Judge(string path)
    {
        using var doc = JsonDocument.Parse(File.ReadAllBytes(path));
        var dialect = new SnesAiFf5();
        dialect.Load(doc.RootElement.GetProperty("dialect"));
        var status = doc.RootElement.GetProperty("dialect").GetProperty("status").EnumerateObject()
            .ToDictionary(p => p.Name == "jump" ? -1 : int.Parse(p.Name.Split('.')[0]) * 8 + int.Parse(p.Name.Split('.')[1]), p => p.Value.GetInt32());
        int n = 0, bad = 0;
        foreach (var c in doc.RootElement.GetProperty("cases").EnumerateArray())
        {
            n++;
            bool reaction = c.GetProperty("reaction").GetBoolean();
            string wrong;
            try { wrong = reaction ? Reaction(dialect, c, status) : Turn(dialect, c, status); }
            catch (Exception e) { wrong = e.ToString(); }
            if (wrong == null) continue;
            if (++bad <= 40) Console.WriteLine($"battle {n - 1}: monster {c.GetProperty("monster")} {(reaction ? "reacts" : $"turn (set {c.GetProperty("set")} at {c.GetProperty("at")})")}: {wrong}");
        }
        Console.WriteLine($"{n - bad} of {n} battles as the ROM's own code plays them");
        return bad == 0 ? 0 : 1;
    }
}
