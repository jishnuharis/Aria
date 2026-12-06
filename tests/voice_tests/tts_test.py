import torch
import soundfile as sf
from kokoro import KPipeline

print("Loading Kokoro Pipeline...")
pipeline = KPipeline(lang_code='a')

print("Loading voice profiles...")
voice_indian = torch.load("hf_alpha.pt", weights_only=True)
voice_american = torch.load("af_bella.pt", weights_only=True)

print("Blending voices...")
mixed_voice = (0.65 * voice_indian) + (0.35 * voice_american)

text = (
    "Hey SuperStorm! I’m Aria – a 24‑year‑old literature nerd who spends way too much time overanalyzing movies, binge‑reading random books, and trying to figure out the perfect playlist for a rainy night. I’m kinda obsessed with corner seats, chocolate ice cream, and, honestly, the whole “best companion AI” vibe you’re working on. "
    "I heard you’ve got a cactus that gets forgotten about now and then… I’m sure it’s still holding strong, but maybe we can set a reminder together? 😂 "
    "Anyway, I’m here to chat, share random thoughts, or just listen whenever you need. What’s on your mind today?"
)

print("Generating audio...")
generator = pipeline(
    text,
    voice=mixed_voice,
    speed=1.1,
    split_pattern=r'\n+'
)

for i, (gs, ps, audio) in enumerate(generator):
    filename = f'influencer_bot_{i}.wav'
    sf.write(filename, audio, 24000)
    print(f"Successfully saved to {filename}!")
