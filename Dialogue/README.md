# DialogueStandalone

This folder contains a standalone version of the dialogue data and NPC trigger script. It is decoupled from the Hero Combat UI/controller and relies only on small interfaces you implement.

## What is included
- Data containers: `HeroDialogueLine`, `HeroDialogueNode`, `HeroDialogueChoice`, `HeroDialogueShopItem`
- Interfaces: `IDialogueUI`, `IDialogueInteractor`, `IDialogueInteractable`
- NPC trigger: `NpcDialogue`

## How to use
1) Create your own dialogue UI component that implements `IDialogueUI`.
2) (Optional) Create a player/interactor type that implements `IDialogueInteractor`.
3) Add `NpcDialogue` to NPCs, assign your UI component, and populate dialogue lines/nodes.
4) Call `NpcDialogue.Interact(...)` from your interaction system.

## Minimal implementation example
```csharp
using System.Collections.Generic;
using UnityEngine;
using HeroCharacter.DialogueStandalone;

public class SimpleDialogueUI : MonoBehaviour, IDialogueUI
{
    public void ShowDialogue(HeroDialogueLine line, IDialogueInteractor interactor = null)
    {
        Debug.Log($"{line.SpeakerName}: {line.Text}");
    }

    public void ShowDialogue(List<HeroDialogueNode> nodes, int startIndex = 0, IDialogueInteractor interactor = null)
    {
        ShowDialogue(nodes[startIndex].Line, interactor);
    }

    public void ShowDialogueWithIntro(HeroDialogueLine introLine, List<HeroDialogueNode> nodes, int startIndex = 0, IDialogueInteractor interactor = null)
    {
        ShowDialogue(introLine, interactor);
    }
}
```

```csharp
using UnityEngine;
using HeroCharacter.DialogueStandalone;

public class PlayerDialogueInteractor : MonoBehaviour, IDialogueInteractor
{
}
```

```csharp
using UnityEngine;
using HeroCharacter.DialogueStandalone;

public class InteractionExample : MonoBehaviour
{
    [SerializeField] NpcDialogue npcDialogue;
    [SerializeField] PlayerDialogueInteractor interactor;

    void Update()
    {
        if (Input.GetKeyDown(KeyCode.E))
        {
            npcDialogue.Interact(interactor);
        }
    }
}
```

## Notes
- `NpcDialogue` can auto-find the first `MonoBehaviour` in the scene that implements `IDialogueUI` if none is assigned.
- If you want to include shop/item options in your UI, use the `HeroDialogueShopItem` data from `HeroDialogueNode.ShopItems`.
- This folder is a reference implementation and does not depend on Hero Combat-specific classes.
