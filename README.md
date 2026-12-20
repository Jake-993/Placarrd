# Placarrd

Rule-based poster overlays and collections for [Silo](https://siloserver.org). Placarrd reads your other services, works out which overlays each movie and show should have today, draws them onto the poster and uploads it to Silo. When an overlay stops applying, the original poster goes back.

![Designer](screens/designer.png)

## Features

- **Overlays from rules**: *Season 3 in 5 days*, *Leaving in 6 days*, *#2 on the server*, *4K*, *Trending this week* and more, all editable. 24 starters included.
- **Seasonal overlays**: give any overlay dates and it switches itself on each year. Includes a pack of decorated frames: Christmas tinsel, New Year confetti, winter snow, Valentine's hearts, Easter bunting, summer and Halloween cobwebs.
- **Visual designer**: text, shapes, ribbons, fades and your own images, previewed on your real library, with a TV preview that flags text too small to read from the sofa.
- **Share overlays**: send a set as a share code or file, and preview someone else's before importing it.
- **Many sources**: Silo, Sonarr, Radarr, Maintainerr, Tautulli, Tracearr, TMDB, Trakt, Simkl and Seerr. All optional.
- **Collections**: keep Silo collections and Home rows filled from rules or from TMDB, MDBList, Trakt, IMDb, Letterboxd, Simkl and Seerr lists, filtered by language, genre and release year.
- **Coming soon placeholders**: put upcoming titles on Silo before they're out.
- **Instant updates**: Sonarr and Radarr webhooks refresh just the title that changed.
- **REST API**: everything the UI does, with labels other apps can put on posters.
- **Safe by default**: dry runs, original posters backed up, nothing uploaded until you say so.
- **Works on phones** as well as desktops.

![Collections](screens/collections.png)

## Install

```yaml
services:
  placarrd:
    image: ghcr.io/jake-993/placarrd:latest
    container_name: placarrd
    ports:
      - "7272:7272"
    environment:
      TZ: Europe/London
    volumes:
      - ./placarrd:/data
    restart: unless-stopped
```

Run `docker compose up -d`, open `http://<host>:7272` and follow the setup wizard. Set `PLACARRD_USERNAME` and `PLACARRD_PASSWORD` if the port is reachable from outside your network.

To update: `docker compose pull && docker compose up -d`.

## Docs

- [Install and run](docs/install.md): full compose options, updating, login, run safety
- [Sources](docs/sources.md): what each service gives you and the keys it needs
- [Overlays](docs/overlays.md): rules, slots, designs, text formatting, sharing
- [Collections](docs/collections.md): rules and list collections, rows, posters, missing titles
- [Coming soon placeholders](docs/placeholders.md)
- [Webhooks](docs/webhooks.md): instant updates from Sonarr and Radarr
- [API](docs/api.md): the `/api/v1` REST API and labels
- [Development](docs/development.md): running locally and tests
- [Changelog](CHANGELOG.md)

## Licence

MIT. Fonts are under the SIL Open Font License (see `fonts/README.md`). Placarrd is an independent project and isn't affiliated with Silo Media L.L.C. "Silo" is their trademark.
