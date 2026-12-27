#if PRKIT_PORTS
using System.Linq;
using HarmonyLib;
using Last.Battle;

namespace PrKit.Ff4
{
    // The most one hit does. MAX_HIT_VALUE in game_constant_int.csv doesn't reach it: 9999 is written into the damage
    // calculator (every 9999 in the DLL's battle code, 2026-12-27; the rest are names' and pictures' tables). A heal keeps
    // the game's own limit: RecoveryExection has none, the healed HP stop at the maximum. All of them change or none.
    public static class SnesHitLimit
    {
        public const int Vanilla = 9999;

        static readonly (string Method, int Count)[] Sites = { ("PhysicalExecution", 1), ("MagicExecution", 2), ("ThrowExecution", 1) };

        public static int Now { get; private set; } = Vanilla;

        public static string Apply(int max)
        {
            if (max <= 0) return $"the game's own ({Now})";
            var methods = Sites.Select(s => (Method: AccessTools.Method(typeof(ClacExecuteFF4), s.Method), s.Count)).ToList();
            foreach (var (method, count) in methods)
                if (NativeLiterals.Find(method, Vanilla, count, out string why) == null) return "not changed: " + why;
            foreach (var (method, count) in methods)
                if (NativeLiterals.Set(method, Vanilla, max, count) is string why) return "failed: " + why;
            Now = max;
            return $"{max}";
        }
    }
}
#endif
