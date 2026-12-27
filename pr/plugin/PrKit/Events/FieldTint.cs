using System;
using UnityEngine;
using Object = UnityEngine.Object;

namespace PrKit
{
    // The room in fewer colors, the people in their own: the SNES takes a fixed color from its background layers (color
    // math on BG1 and BG2, not on the objects), as FF IV's event command F9 does. The PR's own ColorFade lays a color over
    // the whole picture, people too.
    //
    // The field's tile layers are drawn first, at render queues 2450 to 2456, and the people after them (3000). Three
    // plain rectangles over the view between the two subtract the color exactly, clamped at 0, with the blend factors that
    // the engine's own color shader has: the picture inverted, the color added, inverted back.
    //
    //   KIT:tint toggle <red> <green> <blue> <level 0-31> <frames a level>       a script command; it is done when the
    //       color is there. Colors: not 0 takes that color down. With a tint on, any toggle takes it off again.
    public static class FieldTint
    {
        public const string Command = "KIT:tint";
        const int FirstQueue = 2470, Layer = 9;      // a layer the field's camera draws and the minimap's doesn't

        public sealed class Tint
        {
            public bool Red, Green, Blue;
            public int Level, FramesALevel = 1;      // how much is taken, of 31
        }

        public static Tint Now { get; private set; }         // what stays until it is taken off (a map change keeps it)
        public static string Status = "none";
        static float shown;                                  // the level on screen (its way there included)
        static float from, since;
        static bool toOff;

        static GameObject root;
        static readonly SpriteRenderer[] layers = new SpriteRenderer[3];
        static Camera camera;
        static int cameraSought;
        static bool noShader;

        public static void Enable(HarmonyLib.Harmony h, Func<bool> active)
        {
            SysCalls.Register(h, Command, (args, mc) => Run(args, mc == null || mc.IsFirstClock()), active);
            Harness.Register("tint", args =>
            {
                if (args.Length > 0 && args[0] == "off") Clear();
                else if (args.Length == 6) Run(args, true);
                else if (args.Length > 0 && args[0] == "renderers") return "tint: " + RoomBackdrops.Renderers();
                return $"tint: {Describe()}";
            }, "tint [off | toggle R G B LEVEL FRAMES | renderers]: the color taken from the room's picture (FieldTint)");
        }

        static string Describe() => $"{(Now == null ? "none" : $"{(Now.Red ? "red " : "")}{(Now.Green ? "green " : "")}{(Now.Blue ? "blue " : "")}-{Now.Level}/31")}, on screen {shown:0.#}; {Status}";

        // -> 1 while the color is on its way
        static int Run(string[] args, bool first)
        {
            if (args.Length != 6 || args[0] != "toggle") return 0;
            if (first)
            {
                if (Now != null) toOff = true;
                else
                {
                    var t = new Tint
                    {
                        Red = args[1] != "0", Green = args[2] != "0", Blue = args[3] != "0",
                        Level = Math.Clamp(int.Parse(args[4]), 0, 31), FramesALevel = Math.Max(1, int.Parse(args[5])),
                    };
                    if (t.Level == 0 || !(t.Red || t.Green || t.Blue)) return 0;        // nothing taken: no tint is on
                    Now = t;
                    toOff = false;
                }
                from = shown;
                since = Time.time;
            }
            return Step() ? 1 : 0;
        }

        // the color a step nearer to where it goes -> whether it is still on its way
        static bool Step()
        {
            if (Now == null) return false;
            float went = (Time.time - since) * 60f / Now.FramesALevel;
            float end = toOff ? 0 : Now.Level;
            shown = toOff ? Mathf.Max(end, from - Mathf.Floor(went)) : Mathf.Min(end, from + Mathf.Floor(went));
            Show();
            if (shown != end) return true;
            if (toOff) Clear();
            return false;
        }

        // the picture's own colors again (a new game, another save)
        public static void Clear()
        {
            Now = null;
            shown = 0;
            toOff = false;
            Show();
        }

        // every frame: on its way (its script may be gone by then), over the view of the field's camera, off anywhere else
        public static void Tick()
        {
            if (Now != null) Step();
            else if (root != null && root.activeSelf) Show();
        }

        static void Show()
        {
            try
            {
                bool on = Now != null && shown > 0 && FieldMaps.Controller != null;
                if (on && (camera == null || !camera.isActiveAndEnabled)) camera = Find();
                on &= camera != null && Build();
                if (root == null) return;
                if (root.activeSelf != on) root.SetActive(on);
                if (!on) return;
                float c = shown / 31f;
                layers[1].material.SetColor("_Color", new Color(Now.Red ? c : 0, Now.Green ? c : 0, Now.Blue ? c : 0, 0));
                var at = camera.transform.position;
                root.transform.position = new Vector3(at.x, at.y, at.z + Mathf.Max(camera.nearClipPlane + 1, 10));
                Status = $"over {camera.name}";
            }
            catch (Exception e) { Hooks.WarnOnce("fieldtint.show", e); Clear(); }
        }

        static Camera Find()
        {
            if (Time.frameCount - cameraSought < 10) return null;
            cameraSought = Time.frameCount;
            foreach (var c in Object.FindObjectsOfType<Camera>())
                if (c != null && c.isActiveAndEnabled && c.name.StartsWith("CameraTileMap", StringComparison.Ordinal)) return c;
            return null;
        }

        static bool Build()
        {
            if (root != null) return true;
            if (noShader) return false;
            var shader = Shader.Find("Hidden/Internal-Colored");
            if (shader == null) { noShader = true; Status = "no color shader in this game"; Kit.Warn("[tint] " + Status); return false; }
            root = new GameObject("PrKit field tint") { layer = Layer };
            Object.DontDestroyOnLoad(root);
            var white = Texture2D.whiteTexture;
            for (int i = 0; i < 3; i++)
            {
                var go = new GameObject("PrKit field tint " + i) { layer = Layer };
                go.transform.SetParent(root.transform, false);
                go.transform.localScale = new Vector3(4000, 4000, 1);
                var sr = go.AddComponent<SpriteRenderer>();
                sr.sprite = Sprite.Create(white, new Rect(0, 0, white.width, white.height), new Vector2(0.5f, 0.5f), white.width);
                var m = new Material(shader) { renderQueue = FirstQueue + i };
                m.SetInt("_ZTest", 8);                          // always
                m.SetInt("_ZWrite", 0);
                m.SetInt("_Cull", 0);
                m.SetInt("_SrcBlend", i == 1 ? 1 : 4);          // the color added; the others: white by what the picture isn't
                m.SetInt("_DstBlend", i == 1 ? 1 : 0);
                m.SetColor("_Color", Color.white);
                sr.material = m;
                layers[i] = sr;
            }
            return true;
        }
    }
}
