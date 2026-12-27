using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using PrKit.Events;
using Op = PrKit.Events.PrScriptBuilder.Op;

// PrKit/Events/PrScriptBuilder.cs: the scripts the event VM writes for the game's interpreter.
static class PrScriptChecks
{
    static void Eq<T>(T want, T got, string what)
    {
        if (!EqualityComparer<T>.Default.Equals(want, got)) throw new Exception($"{what}: want {want}, got {got}");
    }

    static List<Op> Steps(int dir, int n) => new List<Op> { PrScriptBuilder.Make("Move", new object[] { dir, n, -1 }) };

    // the script as the interpreter reads it: "mnemonic first-operands", in order
    static string[] Read(PrScriptBuilder b)
    {
        using var doc = JsonDocument.Parse(b.ToJson());
        return doc.RootElement.GetProperty("Mnemonics").EnumerateArray().Select(m =>
            m.GetProperty("mnemonic").GetString() + " " + string.Join(",", m.GetProperty("operands").GetProperty("iValues").EnumerateArray().Take(2).Select(v => v.GetInt32()))).ToArray();
    }

    // the party and the view step in one block, so neither waits for the other
    public static void View()
    {
        var b = new PrScriptBuilder("t");
        b.Puppet(-1001, Steps(1, 3), true, view: Steps(1, 3));
        var ops = Read(b);
        Eq(1, ops.Count(o => o.StartsWith("Call ")), "one call");
        Eq(1, ops.Count(o => o.StartsWith("ExecPuppet ")), "one block started");
        var puppets = ops.Select((o, at) => (o, at)).Where(x => x.o.StartsWith("SetPuppet ")).ToArray();
        Eq("SetPuppet 0,-1001|SetPuppet 1,0", string.Join("|", puppets.Select(p => p.o)), "the party and the view");
        Eq(2, ops.Count(o => o == "Move 1,3"), "each its steps");
        Eq(3, ops.Count(o => o.StartsWith("Exit ")), "the script's end and each one's own");

        b.Clear();
        b.Puppet(5, Steps(2, 1), true);
        Eq(1, Read(b).Count(o => o.StartsWith("SetPuppet ")), "somebody else's steps leave the view alone");
        b.Clear();
        b.Puppet(-1001, new List<Op>(), true);
        Eq(true, b.Empty, "nothing to do, no block");
        b.Puppet(-1001, new List<Op>(), true, view: Steps(3, 2));
        Eq("SetPuppet 0,0", Read(b).Single(o => o.StartsWith("SetPuppet ")), "the view alone (a hidden party)");
    }

    public static void First()
    {
        var b = new PrScriptBuilder("t");
        b.First(PrScriptBuilder.View, new List<Op>());
        Eq(true, b.Empty, "nothing to do");
        b.Add("Wait");
        b.First(PrScriptBuilder.View, Steps(4, 1));
        Eq("Call Wait", string.Join(" ", b.Main.Select(o => o.Mnemonic)), "before all that gathered");
    }
}
