"""Bake room setup captions into a small, antialiased monochrome atlas."""
from PIL import Image, ImageDraw, ImageFont

labels = {
    "starting": ("Starting room setup", "Hold the headset still"),
    "mapping": ("Map your room", "Look slowly around you"),
    "touch": ("Measure the floor", "Show an open hand"),
    "reach": ("Touch the floor", "Rest your palm flat on it"),
    "hold": ("Hold your hand still", "Keep your palm on the floor"),
    "lift": ("Lift your hand", "Raise it 8 cm to confirm"),
    "controller": ("Measure the floor", "Rest controller, hold trigger"),
    "grip_hold": ("Hold the trigger", "Keep the controller still"),
    "floor_set": ("Floor measured", "Stand up when ready"),
    "rise": ("Stand up", "Look towards familiar features"),
    "move": ("Move to the centre", "Stand where you want to play"),
    "recognising": ("Finding your room", "Look around slowly"),
    "aligning": ("Setting your centre", "Face forward and hold still"),
    "saving": ("Saving your room", "Hold still a moment"),
    "saved": ("Room saved", "Setup complete"),
    "failed": ("Setup incomplete", "Try again"),
}

width, height = 368, 104
title = ImageFont.load_default(size=31)
body = ImageFont.load_default(size=23)
print(f"enum {{ CUE_W = {width}, CUE_H = {height} }};")
print("enum cue_phase {", ", ".join(n.upper() for n in labels), ", CUE_COUNT };")
print("static const char *const cue_tokens[] = {", ", ".join(f'"{n}"' for n in labels), "};")
print("static const unsigned char cues[CUE_COUNT][CUE_H * CUE_W] = {")
for name, (heading, prompt) in labels.items():
    image = Image.new("L", (width, height))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=10, fill=24, outline=70)
    for text, font, y, ink in ((heading, title, 30, 251), (prompt, body, 67, 218)):
        bounds = draw.textbbox((width // 2, y), text, font=font, anchor="mm")
        assert bounds[0] >= 8 and bounds[2] <= width - 8
        draw.text((width // 2, y), text, font=font, fill=ink, anchor="mm")
    print(f"  [{name.upper()}] = {{")
    raw = image.tobytes()
    for row in range(height):
        print("    " + ",".join(map(str, raw[row * width:(row + 1) * width])) + ",")
    print("  },")
print("};")
