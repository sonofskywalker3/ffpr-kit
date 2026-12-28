using System;
using System.Reflection;
using HarmonyLib;
using Last.UI.KeyInput;
using UnityEngine;

namespace PrKit
{
    // The title screen for the harness's own commands (`newgame`, `load`): through its menu, as a player goes.
    //
    // A launch's title loads what every field and fight shares in the background (SceneTitle.RequestPreload: the characters',
    // the field's, the effects', the sounds' files). The idle title takes no key until that's done, so a player's New Game
    // or Load always comes after it. A command given straight to the title can come in the middle, and then the new field's
    // own loads may never end: "map 0, field state ChangeMap" for good, only ever on a launch's first New Game or Load.
    //
    // FF V and VI also play a show on the idle title: the logo sequence after the start, and the demo once it's left alone.
    // Opening the menu ends it. Under a command given past the menu it runs on, and the field waits for it (FF VI: 70 s).
    static class HarnessTitle
    {
        const int MenuFrames = 3;           // the menu open this long: the show has seen it, whichever of the two updates first
        const string Idle = "None", Menu = "Select", Held = "?";    // held: the title's states stand still while the show ends
        static readonly MethodInfo loaded = AccessTools.Method(typeof(TitleWindowController), "PreloadCheck"),  // FF V, VI: the preload and the title's own scenes
                                   opens = AccessTools.Method(typeof(TitleWindowController), "ChangeStateFromNoneToSelect");   // too
        static int menuFrames;

        // Every frame before a command to the title: false while its menu isn't there yet (opened here from the idle title
        // once a key would open it; that also ends a show already on). A title past its menu (a New Game under way) needs none.
        public static bool AtMenu(TitleWindowController title)
        {
            string state = Harness.TitleState(title);
            bool takes = Takes(title);
            if (state == Idle && takes) OpenMenu(title);
            menuFrames = state == Menu && takes ? menuFrames + 1 : 0;
            return state == Menu ? menuFrames >= MenuFrames : state != Idle && state != Held;
        }

        // While AtMenu says no: null to go on waiting, else why it never came
        public static string WhyNot(TitleWindowController title, float waited) =>
            waited > 60f ? $"error: the title's menu didn't open (title state {Harness.TitleState(title)})" : null;

        // the idle title's own questions before it answers a key
        static bool Takes(TitleWindowController title) =>
            Il2CppSystem.Fade.FadeManager.Instance?.IsFadeFinish() == true && Preloaded() && loaded?.Invoke(title, null) is not false;

        public static bool Preloaded() => Last.Scene.SceneTitle.PreloadIsFinished();

        // what it does at a key: its own method where it has one, else only the change of state
        static void OpenMenu(TitleWindowController title)
        {
            if (opens != null) opens.Invoke(title, null);
            else title.stateMachine.Change(Enum.Parse<TitleWindowController.State>(Menu));
        }
    }
}
