#if PRKIT_PORTS
using System;
using System.Collections.Generic;
using HarmonyLib;
using PrKit.Events;
using Serial.FF4.Management;

namespace PrKit.Ff4
{
    // Where metal gear stops its wearer. The remaster has the magnetic cave as one area and a story step of its own; on the
    // SNES each map says so (the battle background's upper bit), as long as a switch is on. "magnetism" of the port's "ff4_battle":
    //   {"maps": [SNES map..], "while": 0xE1}
    // Harness: `ff4battle`.
    public static class SnesMagnet
    {
        static HashSet<int> maps = new HashSet<int>();
        static int during;

        public static string Apply(Harmony h)
        {
            if (SnesBattle.Part("magnetism") is not System.Text.Json.JsonElement magnetism) return "the game's own";
            (maps, during) = (SnesBattle.Numbers(magnetism, "maps"), SnesBattle.Number(magnetism, "while", -1));
            return $"{new HookGroup(h, typeof(SnesMagnet), "FF IV magnetic maps").Add(typeof(SpcialFlagData), "IsMagneticForceAreaId", postfix: nameof(Area_Postfix)).Add(typeof(SpcialFlagData), "IsExecutionMagneticForce", postfix: nameof(Party_Postfix), args: Type.EmptyTypes).Apply()}; {maps.Count} maps";
        }

        static bool Here => SnesEventRouter.Current() is { } room && maps.Contains(room.SnesMap) && (during < 0 || SnesBattle.Switch(during));

        public static void Area_Postfix(ref bool __result)
        {
            try { __result = Here; }
            catch (Exception e) { Hooks.WarnOnce("ff4 magnetic map", e); }
        }

        public static void Party_Postfix(SpcialFlagData __instance, ref bool __result)
        {
            try { __result = Here && __instance.IsMagneticForceEquiped(); }
            catch (Exception e) { Hooks.WarnOnce("ff4 magnetic party", e); }
        }
    }
}
#endif
