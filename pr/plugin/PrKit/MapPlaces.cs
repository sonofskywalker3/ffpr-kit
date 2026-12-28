using System;
using System.Collections.Generic;
using System.Linq;
using HarmonyLib;
using Last.Management;
using Last.Map;
using Last.UI;

namespace PrKit
{
    // Which places the world map names. The remasters show a place's name in the map menu's list, and its point bright on
    // the minimap and the map menu, only once the party has been there: each point of the game's gps_point table has a story
    // flag (map_flag), read when the world map's points are made (MapUIManager.LoadGpsAsset -> GpsPoint.Initialize). A mod
    // whose world is open from the start says here which ones show anyway:
    //     MapPlaces.Named = point => true;       // a gps_point id: true named, false not, null as the game has it
    //     MapPlaces.Apply(harmony);
    // It is asked for each point on each load of a world map, and only what the map shows changes: no story flag is set, so
    // a save made with it is the game's own. Points the game keeps off the map (display_flag 0) stay off.
    public static class MapPlaces
    {
        public static Func<int, bool?> Named;

        static bool applied, hooked;
        public static bool Hooked => hooked;

        public static bool Apply(Harmony h, string logTag = "[kit]")
        {
            if (applied) return hooked;
            applied = true;
            hooked = Hooks.Patch(h, typeof(GpsPoint), "Initialize", typeof(MapPlaces), prefix: nameof(Initialize_Prefix));
            Harness.Register("mapplaces", Command, "mapplaces [menu]: the places the world map names and those it doesn't (menu: open the map menu first); with the menu open, its list");
            Kit.Info($"{logTag} map places: {(hooked ? "the mod says which the world map names" : "no hook, as the game has them")}");
            return hooked;
        }

        // __2: the point's story flag as the game read it
        public static void Initialize_Prefix(GpsPoint __instance, ref bool __2)
        {
            try { __2 = Named?.Invoke(__instance.Id) ?? __2; }
            catch (Exception e) { Hooks.WarnOnce("map-places", e); }
        }

        static string Name(GpsPoint p) => p.AreaId == 0 ? "-" : MessageManager.Instance?.GetMessage(p.AreaMesId, false) ?? "?";

        // what the map shows now (tests): the minimap's points as the game made them, and the open menu's own rows
        public static string Describe()
        {
            var points = MapUIManager.Instance?.gpsOverlay?.gpsPointList;
            if (points == null) return "no world map";
            var all = new List<GpsPoint>();
            foreach (var p in points)
                if (p != null) all.Add(p);
            string List(bool named) => string.Join(", ", all.Where(p => p.IsTraverse == named).Select(p => $"{p.Id} {Name(p)}"));
            var text = $"map {MapUIManager.Instance.gpsCommonData?.MapId}: {all.Count(p => p.IsTraverse)} of {all.Count} points named: {List(true)} | not: {List(false)}";
            var menu = GpsMenuUIManager.Instance;
            var rows = menu != null && menu.IsOpen ? menu.controller?.listController?.placeContentList : null;
            if (rows == null) return text + " | menu closed";
            var shown = new List<string>();
            for (int i = 0; i < rows.Count; i++)
                if (rows[i] != null && rows[i].gameObject.activeSelf) shown.Add(rows[i].AreaMessage);
            return $"{text} | menu: {shown.Count} rows: {string.Join(", ", shown)}";
        }

        static string Command(string[] a)
        {
            if (a.Length > 0 && a[0] == "menu")
            {
                var map = UnityEngine.Object.FindObjectOfType<FieldMap>();
                if (map == null) return "error: not on the field";
                map.RequestShowGpsMenu(false);
            }
            return "mapplaces: " + Describe();
        }
    }
}
