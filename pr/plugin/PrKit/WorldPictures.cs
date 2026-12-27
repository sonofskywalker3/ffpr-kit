using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Last.Management;
using Last.Map;
using UnityEngine;
using UnityEngine.UI;

namespace PrKit
{
    // The world pictures of a mod whose worlds have other land: the corner minimap's (Last.UI.GpsOverlayController) and the map
    // menu's (Last.UI.KeyInput.GpsMenuMapController). The game keeps them as finished drawings of its maps, cell for cell, so
    // they are put together anew from its own: each cell of the mod's world shows the cell of the game's picture that has the
    // same land. No picture ships, only the list of cells (world_pictures.json, written with the mod's worlds by the porter).
    //
    //   WorldPictures.Load(file);      in the plugin's Load
    //   WorldPictures.Tick();          once a frame
    //   file: {"maps": {"<map id>": "<picture>"}, "pictures": {"<picture>": {"was": [w, h], "is": [w, h], "runs": [[y, x, how many,
    //          the source's y, x, how far the source moves a cell (0 or 1)]]}}}
    //
    // No hooks, as MinimapMarks: the two views are looked at while they are shown, and a picture that isn't the mod's yet is
    // swapped for the mod's, made once. The high contrast minimap makes its copy of either and this one of its copy.
    public static class WorldPictures
    {
        const string Suffix = " (the mod's world)", HighContrast = "_hc";
        static readonly Dictionary<int, WorldPlan> maps = new Dictionary<int, WorldPlan>();
        static readonly Dictionary<IntPtr, (Sprite Game, Sprite Made)> made = new Dictionary<IntPtr, (Sprite, Sprite)>();
        static float next;
        public static string Status = "none";

        public static string Load(string file)
        {
            maps.Clear();
            made.Clear();
            if (!File.Exists(file)) return Status = "none";
            try
            {
                foreach (var pair in WorldPlan.Read(File.ReadAllText(file))) maps[pair.Key] = pair.Value;
                return Status = $"{maps.Values.Distinct().Count()} world pictures of the mod's";
            }
            catch (Exception e)
            {
                Kit.Warn($"[world pictures] {Path.GetFileName(file)}: {e.Message}");
                return Status = "bad file";
            }
        }

        public static void Tick()
        {
            if (maps.Count == 0 || Time.unscaledTime < next) return;
            try
            {
                var ui = MapUIManager.Instance;
                if (ui == null || !maps.TryGetValue(ui.gpsCommonData?.MapId ?? 0, out var plan)) return;
                var gps = ui.gpsOverlay;
                if (gps != null && gps.gameObject.activeInHierarchy) Show(gps.gpsView?.image, plan);
                var menu = GpsMenuUIManager.Instance;
                if (menu != null && menu.IsOpen) Show(menu.controller?.mapController?.view?.backGround, plan);
            }
            catch (Exception e) { Hooks.WarnOnce("world-pictures", e); next = Time.unscaledTime + 5f; }
        }

        static void Show(Image image, WorldPlan plan)
        {
            var sprite = image?.sprite;
            if (sprite == null || sprite.texture == null || sprite.name.Contains(Suffix)) return;
            if (!made.TryGetValue(sprite.Pointer, out var ours) || ours.Game == null || ours.Made == null)
                made[sprite.Pointer] = ours = (sprite, Make(sprite, plan));
            image.sprite = ours.Made;
        }

        static Sprite Make(Sprite game, WorldPlan plan)
        {
            var t = game.texture;
            var tex = new Texture2D(t.width, t.height, TextureFormat.RGBA32, false) { name = t.name + Suffix };
            var px = PaintedTextures.Pixels(t);
            var from = plan.Points(t.width, t.height);
            var to = new Color32[px.Length];
            for (int i = 0, n = from.Length / px.Length; i < to.Length; i++)
            {
                int r = n / 2, g = r, b = r, a = r;
                for (int k = i * n; k < i * n + n; k++) { var c = px[from[k]]; r += c.r; g += c.g; b += c.b; a += c.a; }
                to[i] = new Color32((byte)(r / n), (byte)(g / n), (byte)(b / n), (byte)(a / n));
            }
            tex.SetPixels32(to);
            tex.filterMode = t.filterMode;
            tex.wrapMode = TextureWrapMode.Clamp;
            tex.Apply(false, true);
            var sprite = Sprite.Create(tex, game.rect, new Vector2(game.pivot.x / game.rect.width, game.pivot.y / game.rect.height), game.pixelsPerUnit);
            bool contrast = game.name.EndsWith(HighContrast, StringComparison.Ordinal);      // that minimap knows its own copies by it
            sprite.name = contrast ? game.name.Substring(0, game.name.Length - HighContrast.Length) + Suffix + HighContrast : game.name + Suffix;
            UnityEngine.Object.DontDestroyOnLoad(tex);
            UnityEngine.Object.DontDestroyOnLoad(sprite);
            Status = $"{game.name}: {plan.OldWidth} x {plan.OldHeight} cells drawn as {plan.Width} x {plan.Height}";
            Kit.Info($"[world pictures] {Status}");
            return sprite;
        }
    }
}
