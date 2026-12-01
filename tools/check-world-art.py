#!/usr/bin/env python3
"""
Every marker and unit in the Unity world must resolve to art.

The whole point of the standee/prop work is that nothing renders as a coloured
cube any more. That is easy to regress and invisible in CI, because CI does not
compile or run Unity: add an NPC whose name has no portrait, or rename a marker
so it stops matching a PropArt rule, and it silently goes back to being a box.
This mirrors the C# resolution order in Python and fails when anything falls
through it.

Mirrored from:
  Rendering/MarkerArt.Resolve   — container -> chest, talk -> standee, else prop,
                                  then standee, then a neutral standee
  Rendering/UnitSpriteSkinner.Resolve — standee(name) -> standee(class)
                                  -> standee(faction) -> battle token
  Rendering/WorldArt.Standee    — exact name, then first word

Run: python3 tools/check-world-art.py
"""
import glob, os, re, struct, sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
SCRIPTS = os.path.join(ROOT, "Assets", "Scripts")
RES = os.path.join(ROOT, "Assets", "Resources")

def names_in(folder):
    d = os.path.join(RES, folder)
    if not os.path.isdir(d):
        return set()
    return {f[:-4] for f in os.listdir(d) if f.endswith(".png")}

def prop_rules():
    """Parse the keyword table out of PropArt.cs, in declaration order."""
    src = open(os.path.join(SCRIPTS, "Rendering", "PropArt.cs"), encoding="utf-8").read()
    rules = []
    for m in re.finditer(r'\(new\[\] \{ ((?:[^{}])*) \}, "([a-z_]+)", ([0-9.]+)f\)', src, re.S):
        keys = [k.strip().strip('"') for k in m.group(1).replace("\n", " ").split(",") if k.strip()]
        rules.append((keys, m.group(2)))
    return rules

def cs_sources():
    return sorted(glob.glob(os.path.join(SCRIPTS, "**", "*.cs"), recursive=True))

MAKE = re.compile(r'Make(Npc|Examine|Exit|Container|Marker)\(\s*grid\s*,\s*')
# Only the fields that are actually PASSED to a Make* call as the label. A blanket
# \w*[Ll]abel match sweeps in every dialogue choice label in the game.
LABEL_FIELD = re.compile(
    r'\b(?:examineLabel|followLabel|echoLabel2?|fightLabel|bonusFightLabel|leaveLabel|'
    r'revealNpcLabel|resolutionNpcLabel)\s*=\s*("(?:[^"\\]|\\.)*")')
HOLE = re.compile(r'\{[^{}]*\}')
STRINGS = re.compile(r'"((?:[^"\\]|\\.)*)"')

def _arg_expr(text, start):
    """The first argument's source text, from `start` to the comma that ends it.

    Not a regex job: the argument can be a ternary, an interpolated string or a
    call, all of which contain commas and parentheses of their own."""
    depth, i, in_str, out = 0, start, False, []
    while i < len(text):
        c = text[i]
        if in_str:
            if c == "\\":
                out.append(text[i:i + 2]); i += 2; continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif c == "," and depth == 0:
            break
        out.append(c); i += 1
    return "".join(out)

def _is_label(lit):
    """A marker label, not a separator or a formatting scrap. Pulling literals out
    of ternaries and interpolations also picks up things like ":" and " - "."""
    lit = lit.strip()
    if len(lit) < 4 or sum(c.isalpha() for c in lit) < 3:
        return False
    # "name + \" - here, now\"" leaves a tail that is not a label on its own.
    return lit[0].isalnum()

def _split_interpolated(raw):
    """Literal segments of an interpolated string, with the {...} holes removed.

    A segment is not a whole label - the runtime label is the segments plus
    whatever the holes evaluate to - so these are only good enough to check for
    keyword collisions, never for art coverage."""
    return [seg.strip() for seg in HOLE.sub("\u0000", raw).split("\u0000") if len(seg.strip()) >= 4]

def harvest_labels(text):
    """Every marker label in a file, including the ones that are not plain literals.

    The first version of this gate matched only `Make*(grid, "literal"`, and every
    label bug found so far hid in the gap: a ternary arm ("A street child, watching
    the stalls"), an interpolated string ($"Pedestal — ...place a token"), and a
    field assigned elsewhere (examineLabel = "The deconsecrated chapel"). Those are
    exactly the labels nobody eyeballs, so they are exactly where a keyword
    collision survives."""
    found, partial = [], []
    for m in MAKE.finditer(text):
        expr = _arg_expr(text, m.end())
        interpolated = "$\"" in expr
        for lit in STRINGS.findall(expr):
            lit = lit.strip()
            if not _is_label(lit):
                continue
            if interpolated and ("{" in lit or "}" in lit):
                partial.extend(_split_interpolated(lit))
            else:
                found.append((m.group(1), lit))
    for m in LABEL_FIELD.finditer(text):
        for lit in STRINGS.findall(m.group(1)):
            lit = lit.strip()
            if _is_label(lit):
                found.append(("Examine", lit))   # these fields are passed to Make* as the label
    return found, partial

def check_assets(props, standees):
    """The generated art must actually import as what the C# asks Resources.Load for.

    This is the quiet failure mode: get an importer setting wrong and
    Resources.Load returns null for everything, every marker falls back to a cube,
    and every other check in this file still passes because the NAMES all line up.
    CI never opens Unity, so nothing else would notice."""
    bad = []
    def field(meta_text, name):
        m = re.search(r"^\s*%s:\s*(.+)$" % re.escape(name), meta_text, re.M)
        return m.group(1).strip() if m else None

    # Sprites, with the bottom-centre pivot the world placement assumes.
    for folder, want in (("Props", ("8", "1", "7")), ("Standees", ("8", "1", "7"))):
        d = os.path.join(RES, folder)
        for png in sorted(glob.glob(os.path.join(d, "*.png"))):
            meta = png + ".meta"
            if not os.path.exists(meta):
                bad.append("%s has no .meta — Unity will assign a fresh GUID per clone" % png)
                continue
            t = open(meta, encoding="utf-8", errors="replace").read()
            got = (field(t, "textureType"), field(t, "spriteMode"), field(t, "alignment"))
            if got != want:
                bad.append("%s imports as %s, needs %s (textureType/spriteMode/alignment)"
                           % (png, got, want))

    # One iso tile must be exactly one floor tile: 128x64 at 128 px/unit.
    for png in sorted(glob.glob(os.path.join(RES, "Art/DCSS/iso/**/*.png"), recursive=True)):
        meta = png + ".meta"
        if not os.path.exists(meta):
            bad.append("%s has no .meta" % png); continue
        t = open(meta, encoding="utf-8", errors="replace").read()
        if field(t, "textureType") != "8":
            bad.append("%s is not a Sprite — Resources.Load<Sprite> returns null" % png)
        if field(t, "spritePixelsToUnits") != "128":
            bad.append("%s is not 128 px/unit, so it will not tile the lattice" % png)
        with open(png, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", head[16:24]) != (128, 64):
            bad.append("%s is not 128x64" % png)

    # A duplicate GUID makes Unity silently drop one of the two assets.
    seen = {}
    for meta in glob.glob(os.path.join(RES, "**", "*.meta"), recursive=True):
        g = field(open(meta, encoding="utf-8", errors="replace").read(), "guid")
        if not g:
            continue
        if g in seen:
            bad.append("duplicate GUID %s: %s and %s" % (g, seen[g], meta))
        seen[g] = meta

    # Art nothing can ever reach is art that silently rotted.
    src = (open(os.path.join(SCRIPTS, "Rendering", "PropArt.cs"), encoding="utf-8").read()
           + open(os.path.join(SCRIPTS, "Rendering", "MarkerArt.cs"), encoding="utf-8").read())
    for name in sorted(props):
        if ('"%s"' % name) not in src:
            bad.append("Props/%s.png is named by no rule and no code path — dead art" % name)
    return bad

def main():
    props, standees, tokens = names_in("Props"), names_in("Standees"), names_in("Sprites")
    rules = prop_rules()
    if not rules:
        print("✗ could not parse any rules out of PropArt.cs", file=sys.stderr)
        return 1

    def prop_for(label):
        low = label.lower()
        for keys, name in rules:
            if any(k in low for k in keys):
                return name if name in props else None
        return None

    def standee_for(label):
        """Mirrors WorldArt.Standee: exact, then progressively shorter prefixes."""
        if not label:
            return None
        if label in standees:
            return label
        probe = label
        while " " in probe:
            probe = probe.rsplit(" ", 1)[0].rstrip(" ,\u2014-:;(")
            if not probe:
                break
            if probe in standees:
                return probe
        return None

    markers, units, fragments = {}, set(), set()
    unit_pat = re.compile(r'displayName\s*=\s*"([^"]+)"')
    for path in cs_sources():
        text = open(path, encoding="utf-8", errors="replace").read()
        whole, frags = harvest_labels(text)
        for kind, label in whole:
            markers.setdefault(label, set()).add(kind)
        fragments.update(frags)
        units.update(unit_pat.findall(text))

    bad, generic = [], []
    for label, kinds in sorted(markers.items()):
        kind = "Npc" if "Npc" in kinds else sorted(kinds)[0]
        if kind == "Container":
            ok = ("chest" in props) or bool(prop_for(label))
        elif kind == "Npc":
            # A talkable marker ends at the neutral standee, so it can only fail if
            # that fallback itself is missing. Landing there is not a cube, but it is
            # a named character wearing a stranger's face — worth saying out loud.
            own = bool(standee_for(label)) or bool(prop_for(label))
            if not own:
                generic.append(label)
            ok = own or "Neutral" in standees
        else:
            ok = bool(prop_for(label)) or bool(standee_for(label))
        if not ok:
            bad.append(("marker/" + kind, label))

    # Units fall back through class and faction; those archetypes must all exist.
    for archetype in ("Fighter", "Barbarian", "Cleric", "Ranger", "Rogue", "Wizard",
                      "Player", "Ally", "Enemy", "Neutral"):
        if archetype not in standees:
            bad.append(("archetype", archetype))
    for name in sorted(units):
        if not (standee_for(name) or name in tokens or "Neutral" in standees):
            bad.append(("unit", name))

    for label in generic:
        print(f"  ! {label!r} has no art of its own — falling back to the generic "
              f"Neutral standee", file=sys.stderr)

    if bad:
        print(f"✗ {len(bad)} thing(s) in the Unity world would render as a coloured cube:",
              file=sys.stderr)
        for kind, label in bad:
            print(f"    {kind:16} {label}", file=sys.stderr)
        print("\n  Add a portrait (tools/gen-portraits-v3.py picks up dialogue speakers and\n"
              "  Unity MakeNpc labels automatically), or a PropArt rule plus a painter in\n"
              "  tools/gen-props.py, then re-run tools/gen-standees.py.", file=sys.stderr)
        return 1

    asset_problems = check_assets(props, standees)
    if asset_problems:
        print("✗ the generated art will not load the way the C# asks for it:", file=sys.stderr)
        for b in asset_problems:
            print("    " + b, file=sys.stderr)
        return 1

    print(f"✓ world art complete: {len(markers)} markers and {len(units)} unit names all "
          f"resolve ({len(props)} props, {len(standees)} standees), and every asset "
          f"imports as the C# expects")
    return 0

if __name__ == "__main__":
    sys.exit(main())
