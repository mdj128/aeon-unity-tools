using System;
using UnityEngine;
using UnityEngine.Video;

namespace HeroCharacter.DialogueStandalone
{
    /// <summary>
    /// Lightweight data container for a single line of dialogue.
    /// </summary>
    [Serializable]
    public class HeroDialogueLine
    {
        [SerializeField] string speakerName;
        [SerializeField, TextArea(2, 4)] string text;
        [SerializeField] Sprite portrait;
        [SerializeField] VideoClip portraitVideo;
        [SerializeField] string portraitVideoUrl;
        [SerializeField] bool loopPortraitVideo = true;

        public string SpeakerName => speakerName;
        public string Text => text;
        public Sprite Portrait => portrait;
        public VideoClip PortraitVideo => portraitVideo;
        public string PortraitVideoUrl => portraitVideoUrl;
        public bool LoopPortraitVideo => loopPortraitVideo;
        public bool HasPortraitVideo => portraitVideo != null || !string.IsNullOrWhiteSpace(portraitVideoUrl);
    }
}
