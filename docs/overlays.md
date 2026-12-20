# Overlays

An overlay is made of three parts.

- **Rules.** Pick any value from any source, then a comparison (*is at most*, *is between*, *contains*, *is one of*, *has a value*…). Choose whether **all** or **any** of the conditions must match, and whether it's for movies, shows or both.
- **Active dates** (optional). Limit an overlay to part of the year, every year: *1 Dec to 27 Dec*, or *28 Dec to 2 Jan*, which runs over New Year. Either end can also be a day counted from Easter Sunday, which moves each year (*Easter −2* is Good Friday, *Easter +1* is Easter Monday). Dates work alongside the rules: in season, the rules still decide which titles get it, and an overlay with dates and no rules goes on every title it applies to. It switches on and off by itself at midnight in Placarrd's time zone, and the next run updates the posters.
- **Slot.** Overlays in the same slot replace each other, and the highest one in the list wins. Overlays in different slots stack, so a movie can show *Just added* in the corner, *#2 on the server* at the top and *4K* together. To let particular overlays in one slot show together, tick them under **Shows with** in an overlay's rules (either side is enough). Ticked overlays are also drawn with it in the designer, so you can line them up.
- **Design.** Built from layers: text, rectangles, pills, circles, corner ribbons, bands, fades (top-to-bottom or sideways) and **your own images**, such as network logos or HDR and Dolby badges, uploaded as PNG. Everything can be dragged, resized and rotated. You can set colour, opacity, outline, font, weight, letter spacing, alignment and shrink-to-fit.
- **Border.** *Add → Border* (or *New → Border overlay*) puts a frame round the poster instead of drawing over it. The whole poster is scaled down, in one step from the clean original, to fit inside the frame, so nothing is cropped or covered. The frame has a colour, an edge width and a corner radius for the poster. It has a text box above the poster and one below. Enter starts a new line, each line has its own colour and size, and a blank line adds a gap. Each edge grows to fit its text, and with no text it's just the edge width. Text takes `{values}` like any label. However much text there is, the poster keeps at least half the height. Border overlays in different slots share one frame, so a top-slot overlay can fill the top text and a bottom-slot overlay the bottom. Other layers draw on top of the frame as usual.

## Seasonal pack

*New → Seasonal pack* adds decorated frames that switch themselves on for their time of year. Pick one, or *Add the whole pack*. They're also in the setup wizard's templates.

| Overlay | Dates | Decoration |
|---|---|---|
| Christmas | 1 Dec to 27 Dec | tinsel round the edge, baubles, holly |
| New Year | 28 Dec to 2 Jan | streamers, confetti, gold sparkles |
| Winter | 3 Jan to 6 Feb | icicles, snowflakes, a snow drift |
| Valentine's | 7 Feb to 14 Feb | a border of hearts |
| Easter | Good Friday to Easter Monday | bunting, painted eggs in the grass |
| Summer holidays | 15 Jul to 31 Aug | sunshine, bunting, waves and a beach ball |
| Halloween | 1 Oct to 31 Oct | cobwebs, spiders, bats, jack-o'-lanterns |

Each one is an image layer covering the poster, clear in the middle, and goes on every title while its dates last. They have their own *Season* slot, so they show with your other overlays, and they sit at the bottom of the list so everything else draws on top. The dates don't overlap. Change the dates, add rules (for example, Halloween only on horror) or add your own text like any other overlay. On a fresh install they come switched off, so no poster changes until you turn them on. The images come with Placarrd and are listed with your own in the image picker.

Text can show any value, with optional formatting:

```
Season {sonarr.premiere_season} {sonarr.premiere_in|when}   → SEASON 3 IN 5 DAYS / TOMORROW / TODAY
Leaving {maintainerr.delete_in|when}                         → LEAVING IN 6 DAYS
Watch before {maintainerr.delete_in|date}                    → WATCH BEFORE THU 24 DEC
{tracearr.viewers} {tracearr.viewers|plural:person:people} watched this
#{tracearr.rank} on the server                               → #2 ON THE SERVER
Back {sonarr.premiere_in|month}                              → BACK MARCH 2027
```

Formatters: `when`, `date`, `date_long`, `month`, `weekday`, `plural:one:many`, `ordinal`, `default:text`, `join:sep`.

The designer previews your real library titles using their real data. It tells you whether a title matches the overlay (or which higher overlay beats it), and it draws the overlay together with the ones ticked under **Shows with**, so you can line them up. With **Auto-switch poster** on, picking an overlay in the list jumps the preview to a title that gets it; switch it off to keep the current poster while you go through your overlays. **Final render** shows the exact image that will be uploaded.

**TV preview** shows the poster the size it looks on a TV home screen seen from the sofa, in a row between other posters, and checks every line of text is big enough to read there. Text under 50 (on the 1000 x 1500 canvas, after shrink-to-fit) is too small: about 12 px on a 1080p TV row. Headlines read best around 100. When something is too small the toggle shows a dot, even with the preview off; click the text in the warning to select its layer.

To reuse parts of one overlay, use **Copy to** on a layer (or on all of them) or on a rule. It adds a copy to another overlay with the same size, style and position, or starts a new overlay with it. The **New** menu can also start an overlay from the current one's design only, its rules only, or both.

18 starter overlays are included. Some are switched off by default. Change them, delete them or add your own.

**Syncing part of the library.** **Apply to Silo** on the Library page does every title, then placeholders and collections. **Sync Movie Overlays** and **Sync Shows Overlays** next to it do only that kind's posters. **Sync this overlay to Silo** in an overlay's rules does only the titles that overlay matches now, plus any whose poster still carries it, so it comes off where it no longer matches. A title's poster is always drawn with every overlay it gets, so other overlays on those titles are kept up to date too. The bar at the top shows how far a run has got and roughly how long is left.

**Sharing designs.** **Share → Share overlays** lets you tick any set of overlays (one, a few or all of them), give the set a name and either **copy a share code** or **download a file**. A share code is one line of text starting with `placarrd1:` that you can paste into a chat, a forum post or a gist. Both carry each overlay's rules, design and images, and "Shows with" pairs between overlays in the set. Your settings, keys and library never go with them.

**Share → Import overlays** takes a share code, a link to a `.placarrd.json` file (or to a gist or page holding a share code), or a file you choose or drop on the dialog. It shows each overlay on a poster before anything is added, says which ones need a service you haven't set up, and lets you untick the ones you don't want. Imported overlays get new ids, so nothing you already have is replaced, and images you already have are reused rather than copied. Click **Save** to keep them. Shared files and codes are cleaned before use, so they can't run code in your browser.
