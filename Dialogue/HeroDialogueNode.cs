using System;
using System.Collections.Generic;
using UnityEngine;

namespace HeroCharacter.DialogueStandalone
{
    [Serializable]
    public class HeroDialogueChoice
    {
        [SerializeField] string responseText;
        [SerializeField] int nextNodeIndex = -1;

        public string ResponseText => responseText;
        public int NextNodeIndex => nextNodeIndex;
    }

    [Serializable]
    public class HeroDialogueNode
    {
        [SerializeField] HeroDialogueLine line = new HeroDialogueLine();
        [SerializeField] List<HeroDialogueChoice> choices = new List<HeroDialogueChoice>();
        [SerializeField] List<HeroDialogueShopItem> shopItems = new List<HeroDialogueShopItem>();
        [SerializeField] bool includeGoodbyeOption = true;

        public HeroDialogueLine Line => line;
        public IReadOnlyList<HeroDialogueChoice> Choices => choices;
        public IReadOnlyList<HeroDialogueShopItem> ShopItems => shopItems;
        public bool IncludeGoodbyeOption => includeGoodbyeOption;
    }

    [Serializable]
    public class HeroDialogueShopItem
    {
        [SerializeField] string itemId;
        [SerializeField] Sprite icon;
        [SerializeField, Min(0)] int goldCost;
        [SerializeField] UnityEngine.Object itemAsset;

        public string ItemId => itemId;
        public Sprite Icon => icon;
        public int GoldCost => goldCost;
        public UnityEngine.Object ItemAsset => itemAsset;
    }
}
