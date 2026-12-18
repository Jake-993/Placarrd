### Added
- Designer: **Copy to** on a layer (or every layer, when none is selected) and on each rule adds a copy to another overlay, keeping size, style and position, or starts a new overlay with it. **Copy all rules to…** does the same for every rule at once.
- Designer: the **New** menu can start an overlay from the current one: its design with new rules, its rules with a new design, or both.
- API: `POST /api/v1/overlays/{id}/copy` copies layers and rules to another overlay, or into a new one.
