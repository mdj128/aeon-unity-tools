using System.Collections.Generic;
using UnityEngine;

namespace HeroCharacter.DialogueStandalone
{
    /// <summary>
    /// NPC-side component that opens the dialogue UI when an interactor triggers it.
    /// </summary>
    [DisallowMultipleComponent]
    [RequireComponent(typeof(Collider))]
    public class NpcDialogue : MonoBehaviour, IDialogueInteractable
    {
        [SerializeField] MonoBehaviour dialogueUIComponent;
        [SerializeField] HeroDialogueLine line = new HeroDialogueLine();
        [SerializeField] List<HeroDialogueNode> dialogueNodes = new List<HeroDialogueNode>();
        [SerializeField, Min(0)] int startingNodeIndex = 0;
        [SerializeField] bool autoFindDialogueUI = true;
        [SerializeField] bool playIntroLineBeforeNodes = true;
        [SerializeField] bool playIntroLineOnce = false;
        [SerializeField, HideInInspector] bool introLinePlayed;

        public void Interact(IDialogueInteractor interactor)
        {
            var ui = ResolveDialogueUI();
            if (ui == null)
            {
                Debug.LogWarning($"[{nameof(NpcDialogue)}] No IDialogueUI found in the scene.", this);
                return;
            }

            if (dialogueNodes != null && dialogueNodes.Count > 0)
            {
                if (playIntroLineBeforeNodes && HasIntroLine() && !(playIntroLineOnce && introLinePlayed))
                {
                    introLinePlayed = playIntroLineOnce;
                    ui.ShowDialogueWithIntro(line, dialogueNodes, startingNodeIndex, interactor);
                }
                else
                {
                    ui.ShowDialogue(dialogueNodes, startingNodeIndex, interactor);
                }
            }
            else
            {
                ui.ShowDialogue(line, interactor);
            }
        }

        bool HasIntroLine()
        {
            return line != null && !string.IsNullOrWhiteSpace(line.Text);
        }

        IDialogueUI ResolveDialogueUI()
        {
            if (dialogueUIComponent != null)
            {
                if (dialogueUIComponent is IDialogueUI ui)
                {
                    return ui;
                }

                Debug.LogWarning($"[{nameof(NpcDialogue)}] Assigned dialogueUIComponent does not implement IDialogueUI.", this);
            }

            if (autoFindDialogueUI)
            {
                var found = FindDialogueUIInScene();
                if (found != null)
                {
                    return found;
                }
            }

            return null;
        }

        static IDialogueUI FindDialogueUIInScene()
        {
#if UNITY_6000_0_OR_NEWER
            var behaviours = FindObjectsByType<MonoBehaviour>(FindObjectsSortMode.None);
#else
            var behaviours = FindObjectsOfType<MonoBehaviour>();
#endif
            foreach (var behaviour in behaviours)
            {
                if (behaviour is IDialogueUI ui)
                {
                    return ui;
                }
            }

            return null;
        }
    }
}
