# Coming soon placeholders

Silo only shows what's on disk, so Placarrd can put a title there before it's out. On each run it looks for **monitored Radarr movies and Sonarr shows with nothing downloaded** whose digital release is within the next 90 days (you can change this, and optionally count cinema dates for movies too). For each one it writes a 2-second "Coming soon" clip (short so it plays to the end instead of landing in Continue Watching) into a placeholder folder:

```
/placeholders/movies/Title (2027) {tmdb-123}/Title (2027) {tmdb-123} {edition-Coming Soon}.mp4
/placeholders/tv/Title (2027) {tvdb-456}/Specials/Title S00E01 - Coming Soon.mp4
```

Silo matches them by the id in the folder name, so they get the right poster and details. Once Silo has scanned them they're ordinary titles, and the **Coming soon** starter overlay puts *Coming soon · On digital Sun 27 Dec* (or *In cinemas*, *Premieres*) on their posters. You can design your own with the *Is a coming-soon placeholder*, *Days until it comes out* and *How it comes out* rules.

When Radarr or Sonarr has the real file, the placeholder folder is deleted (straight away if you've set up [webhooks](webhooks.md), otherwise on the next run) and Silo drops it at its next library scan. Placarrd only ever deletes folders it made itself (each has a `.placarrd-placeholder` marker), and if Radarr or Sonarr can't be reached it leaves the existing placeholders alone.

To set it up:

1. Add two folders to Placarrd's container, for example `/mnt/media/placeholders/movies:/placeholders/movies` and `/mnt/media/placeholders/tv:/placeholders/tv`.
2. Mount the same folders into Silo and add them as their own library (for example "Coming Soon"). Don't add them to Radarr or Sonarr. A separate library keeps the placeholder and the real title apart, so playing a placeholder never marks the real movie as watched.
3. Turn on **Coming soon placeholders** in Settings (or in the setup wizard) and press **Save and test**.

Optional: **Use the real trailer** swaps the stock clip for the title's trailer from YouTube (Radarr's trailer for movies, falling back to TMDB's; TMDB's for shows, so shows need TMDB set up). It tries three a run and keeps the stock clip if YouTube refuses; the run log in Activity says why, and a failed title is tried again the next day or after an update. The image ships yt-dlp with the JavaScript runtime (Deno) YouTube now needs.

**Trailer quality** picks the size: 360p, 480p, 720p (the default), 1080p or Best available (can be 4K). It's a preference, not a filter: Placarrd takes the largest size up to it, or the next size up when a trailer doesn't come that small, and prefers H.264 video with AAC sound in an MP4 at the same size, as the most widely playable. YouTube only serves 360p as a single file; anything bigger comes as separate video and audio that ffmpeg joins (the image includes it). Change the setting and the trailers already downloaded are swapped for the new size, three a run; if a swap fails, the trailer that's there stays and the new size is tried again the next day. Trailers downloaded before this setting existed are 360p. In the API: `GET`/`PATCH /api/v1/placeholders/trailers`.

If someone plays a placeholder, its watched mark and resume point are cleared for that profile as soon as the play ends (on any account, using Silo's admin impersonation for other accounts), so it never shows as watched or sits in Continue Watching.

- Placarrd listens to Silo's realtime events, which announce every playback stop. Silo only opens that stream to a key with the `admin:monitor:read` scope, so Placarrd makes one read-only key for itself on the same account, labelled *Placarrd (placeholder plays)*. You can see it in Silo under API keys; if you delete it, Placarrd makes a new one.
- If Silo won't make that key (an older Silo, or a main key that isn't an admin's), Placarrd reads Silo's playback history every 15 seconds instead.
- The placeholder settings page says which of the two is in use. Each run also still clears any play these missed.
- To leave it to the runs, untick **Clear a placeholder's watched mark and resume point as soon as a play ends**.

Placeholders don't count as *New on Silo*. Turning the feature off removes them all on the next run, and **Remove all placeholders** in Settings removes them straight away.
