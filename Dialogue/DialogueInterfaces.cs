using System.Collections.Generic;

namespace HeroCharacter.DialogueStandalone
{
    /// <summary>
    /// Implement on any object that can open a dialogue UI.
    /// </summary>
    public interface IDialogueUI
    {
        void ShowDialogue(HeroDialogueLine line, IDialogueInteractor interactor = null);
        void ShowDialogue(List<HeroDialogueNode> nodes, int startIndex = 0, IDialogueInteractor interactor = null);
        void ShowDialogueWithIntro(HeroDialogueLine introLine, List<HeroDialogueNode> nodes, int startIndex = 0, IDialogueInteractor interactor = null);
    }

    /// <summary>
    /// Optional marker interface for an interactor (player, NPC, etc.).
    /// </summary>
    public interface IDialogueInteractor
    {
    }

    /// <summary>
    /// Implement on anything that can be interacted with to trigger dialogue.
    /// </summary>
    public interface IDialogueInteractable
    {
        void Interact(IDialogueInteractor interactor);
    }
}
