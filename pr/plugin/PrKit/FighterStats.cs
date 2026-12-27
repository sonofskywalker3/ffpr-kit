#if FF4_BUILD || FF5_BUILD || FF6_BUILD
using System;
using System.Collections.Generic;
using System.Reflection;
using Last.Battle;
using Last.Data;

namespace PrKit
{
    // A fighter's numbers by name, as the battle's formulas read them (what is worn, jobs and statuses counted in), and
    // writes to them that last the battle: the base moves by the difference, everything counted on top stays.
    public static class FighterStats
    {
        public static readonly string[] Names =
        {
            "Level", "Power", "Vitality", "Agility", "Intelligence", "Spirit", "Attack", "Defense", "AbilityDefense", "Magic",
            "AccuracyRate", "AccuracyCount", "EvasionRate", "EvasionCount", "DefenseCount", "MagicDefenseCount", "AbilityDefenseRate",
            "AbilityEvasionRate", "CriticalRate", "DamageDiameter",
        };

        sealed class Accessor { public MethodInfo Read; public object[] Args; public PropertyInfo Base; }
        static readonly Dictionary<string, Accessor> known = new Dictionary<string, Accessor>(StringComparer.OrdinalIgnoreCase);

        static Accessor Of(string name)
        {
            if (known.TryGetValue(name, out var a)) return a;
            string exact = Array.Find(Names, n => n.Equals(name, StringComparison.OrdinalIgnoreCase));
            var t = typeof(CharacterParameterBase);
            // the PR's own spelling of one reader differs from its field's
            var read = exact == null ? null : t.GetMethod(exact == "DamageDiameter" ? "ConfirmedDamageDiemeter" : "Confirmed" + exact);
            a = read == null ? null : new Accessor
            {
                Read = read, Args = read.GetParameters().Length == 0 ? null : new object[] { false }, Base = t.GetProperty("Base" + exact),
            };
            return known[name] = a;
        }

        public static bool Has(string name) => Of(name) != null;
        public static bool CanSet(string name) => Of(name)?.Base != null;

        public static int Get(CharacterParameterBase p, string name) => p != null && Of(name) is Accessor a ? (int)a.Read.Invoke(p, a.Args) : 0;
        public static int Get(BattleUnitData u, string name) => Get(u?.BattleUnitDataInfo?.Parameter, name);

        // returns the number as it reads afterwards (the game's own caps hold)
        public static int Set(CharacterParameterBase p, string name, int value)
        {
            if (p == null || Of(name) is not Accessor a) return 0;
            if (a.Base != null) a.Base.SetValue(p, (int)a.Base.GetValue(p) + value - Get(p, name));
            return Get(p, name);
        }

        public static int Set(BattleUnitData u, string name, int value) => Set(u?.BattleUnitDataInfo?.Parameter, name, value);
    }
}
#endif
