"""Build the four Slop Sans styles: Inter's shapes for that style + Slop Sans's phrase rules.

Slop Sans ships only a Regular, and Chrome can't fake bold or italic on a colour font.
Usage: make_styles.py SlopSans.ttf Inter-Bold.ttf SlopSans-Bold.woff2
Regular uses source/inter-regular.ttf from the Slop Sans repo; the rest use Inter 4.1.
"""
import sys
from copy import deepcopy

from fontTools import subset
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.otlLib.builder import buildCoverage
from fontTools.ttLib import TTFont

slop_path, inter_path, out_path = sys.argv[1:]
font, inter = TTFont(slop_path), TTFont(inter_path)
glyf, hmtx = font["glyf"], font["hmtx"]
regular_width = {g: hmtx[g][0] for g in font.getGlyphOrder()}

inter_shapes = inter.getGlyphSet()
for g in font.getGlyphOrder():
    if g in inter["glyf"].glyphs:
        # Flatten accented letters: some are built from parts Slop Sans doesn't carry.
        flat, pen = DecomposingRecordingPen(inter_shapes), TTGlyphPen(None)
        inter_shapes[g].draw(flat)
        flat.replay(pen)
        glyf[g] = pen.glyph()
        hmtx[g] = inter["hmtx"][g]

# Stretch each letter's piece of squiggle to the new letter width so the wave stays joined.
for g in font.getGlyphOrder():
    base, _, kind = g.rpartition(".")
    if kind == "line":
        width = hmtx[base][0]
        pen = TTGlyphPen(glyf)
        glyf[g].draw(TransformPen(pen, (width / regular_width[base], 0, 0, 1, 0, 0)), glyf)
        glyf[g] = pen.glyph()
        hmtx[g] = (width, 0)
for g in font.getGlyphOrder():
    base, _, kind = g.rpartition(".")
    if kind == "flag":
        glyf[g].recalcBounds(glyf)
        hmtx[g] = (hmtx[base][0], glyf[g].xMin)

# Rich text editors insert non-breaking spaces while you type; let phrases match across them.
for table in font["cmap"].tables:
    if 0xA0 in table.cmap:
        table.cmap[0xA0] = table.cmap[0x20]

# Slop Sans tells the browser that no letter is a safe place to split text, so that phrases still
# match as they are typed. But browsers then re-read the rest of the paragraph for every wrapped
# line, and typing in a long one takes most of a second. Allow a split where a new sentence starts,
# unless it starts with a letter that a listed phrase can carry on with ("It's not X. It's").
cmap = font.getBestCmap()
glyphs = lambda chars: {cmap[ord(c)] for c in chars}
gsub = font["GSUB"].table
calt = next(r.Feature for r in gsub.FeatureList.FeatureRecord if r.FeatureTag == "calt")
keep = gsub.LookupList.Lookup[calt.LookupListIndex[-1]]
[old] = keep.SubTable
run = set(old.InputCoverage[0].glyphs)
space, stops = glyphs(" "), glyphs(".?!")
new_sentence = glyphs("abcdefghklmopqrstuvwxyzABCDEFGHKLMOPQRSTUVWXYZ")  # all but i, j, n
keep.SubTable = []
for before, here in (
    ([run - space], run),
    ([space, run - stops], run),
    ([space, stops], run - new_sentence),
):
    rule = deepcopy(old)
    rule.BacktrackCoverage = [buildCoverage(g, font.getReverseGlyphMap()) for g in before]
    rule.BacktrackGlyphCount = len(before)
    rule.InputCoverage = [buildCoverage(here, font.getReverseGlyphMap())]
    keep.SubTable.append(rule)
keep.SubTableCount = len(keep.SubTable)

# Drop hinting made for Regular, and the passage-scoring tables the extension doesn't use.
options = subset.Options(layout_features=["calt", "kern", "mark", "mkmk"], hinting=False,
                         glyph_names=False, notdef_outline=True, name_IDs=["*"])
options.flavor = "woff2"
s = subset.Subsetter(options)
s.populate(glyphs=font.getGlyphOrder())
s.subset(font)
for table, field in (("OS/2", "usWeightClass"), ("OS/2", "fsSelection"), ("head", "macStyle")):
    setattr(font[table], field, getattr(inter[table], field))
font.cfg["fontTools.ttLib.tables.otBase:USE_HARFBUZZ_REPACKER"] = False  # its packing is 20% larger here
font.flavor = "woff2"
font.save(out_path)
