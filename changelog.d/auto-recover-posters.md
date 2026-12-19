### Fixed
- Thumbnail-sized backups (and titles whose only poster on Silo is a thumbnail or an overlaid one)
  now fix themselves: Placarrd puts the best full-size poster from Silo's metadata providers back,
  as picking it in Silo would, backs that up and overlays it. A title is only skipped when Silo's
  providers have no usable poster. Dry runs never change a poster on Silo.
- Titles whose overlays haven't changed are checked once for a thumbnail backup too, rather than
  being left as they are.
- Restoring a title with a thumbnail backup puts the full-size provider poster back instead.
