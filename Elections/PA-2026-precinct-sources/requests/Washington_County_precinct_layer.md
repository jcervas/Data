# Data request — Washington County, PA election precinct layer

Washington is the one county in this folder with results and no boundaries: 156
precincts whose returns add to the state's published county totals to the vote, and
nothing to draw them on. Everything public is the county's **pre-consolidation**
districting — 180 districts — and the current layer sits behind a token.

**Fill in the bracketed sender details before sending.** They are left blank
deliberately; nothing here contains your name, affiliation or address.

---

## What is public, and why none of it is enough

| Source | Count | Status |
| --- | --- | --- |
| `washingtoncopa.gov/elections/precincts` | **156** precincts | public — PDF polling-place list, no geography |
| `services2.arcgis.com/LgK9DpUhNjdU0HLy/…/Elections_Precincts/FeatureServer/0` | — | **`Token Required`**; the web map that consumes it is public, the layer is not |
| `Political_Polygon` (same org, public) | 66 | municipalities, not precincts |
| PASDA `Washington County Election Precincts 202207`, layer 5 | 180 | public, county-credited, **superseded** |
| State 2020 VTD slice (Census / DOS) | 180 | the same pre-consolidation map |

## How far the public layer actually gets — 120 of 156

This is the part worth knowing before asking. Comparing PASDA's 180 districts
against the county's own current list of 156, municipality by municipality, **every
municipality matches on both sides — 66 of 66, nothing unaccounted for** — and the
consolidation is confined to thirteen of them:

| Municipality | 2022 districts | precincts now |
| --- | --- | --- |
| Washington (city) | 11 | 9 |
| Smith | 7 | 3 |
| Union | 6 | 5 |
| Donora | 5 | 2 |
| Monongahela | 5 | 3 |
| California | 4 | 3 |
| Charleroi | 4 | 2 |
| Fallowfield | 4 | 3 |
| Mt. Pleasant | 4 | 2 |
| Cross Creek | 3 | 1 |
| Robinson | 3 | 1 |
| Independence | 2 | 1 |
| West Finley | 2 | 1 |
| **13 municipalities** | **60** | **36** |

The other **53 municipalities — 120 districts — carry the same count and the same
district numbers in both.** So the public PASDA polygons already describe 120 of the
156 current precincts, if the county confirms those 53 were not redrawn, and the
remaining 36 are each a union of whole 2022 districts inside a single municipality.

What cannot be recovered from names is **which** old districts went into which new
precinct, because several municipalities renumbered as they merged: Donora reported
districts 1, 2, 4, 5 and 7 and now reports 1 and 2; Charleroi had 2, 3, 4 and 6 and
now has 1 and 2; Smith had 1 through 7 and now has 1, 2 and 3. A 60-row crosswalk
closes that, and a crosswalk is a list rather than a GIS deliverable — which makes
it the easier thing to ask for if the layer itself is a problem.

**Caveat to keep in mind, and to put to the county:** matching counts and numbers do
not prove matching lines. A municipality could hold at three districts and still
have moved them. That is exactly why the request asks the county to confirm it,
rather than treating 120 precincts as settled.

---

## 1. Email or letter to the GIS director (try this first)

Christopher Jon Jursa, MS, GISP — Director of GIS
Washington County, 95 West Beau Street, Suite G-11, Washington, PA 15301
724-250-4652

The county publishes no email address for the office, so this goes by phone first
(script in §3) or on letterhead to the address above. If the call yields an address,
send the body below as the email.

> **Subject: Request for the current county election precinct layer (156 precincts)**
>
> Dear Mr. Jursa,
>
> I am [name], [affiliation], assembling a precinct-level dataset of the
> November 3, 2026 Pennsylvania general election. I am writing to ask whether the
> county can share its current election precinct boundary layer.
>
> I have the county's precinct-level returns — the 156 precincts, which add to the
> county totals the Department of State publishes, to the vote. What I lack is the
> geography to put them on, and I would rather ask for the right layer than publish
> an approximation of it.
>
> I have gone as far as the public sources allow:
>
> - The county's **Elections Precinct Map** web map is public, but the service
>   behind it, `Elections_Precincts/FeatureServer/0`, returns `Token Required`.
> - The only public polygon layer in the county's ArcGIS organization,
>   `Political_Polygon`, is the 66 municipalities rather than the precincts.
> - PASDA carries **Washington County Election Precincts 202207**, credited to the
>   county, but it holds the 180 districts in place before consolidation.
> - The Commonwealth's 2020 voting-district file has the same 180.
>
> Comparing that 2022 layer against your current precinct list, the two agree on all
> 66 municipalities, and the consolidation looks confined to thirteen of them —
> Washington city, Smith, Union, Donora, Monongahela, California, Charleroi,
> Fallowfield, Mt. Pleasant, Cross Creek, Robinson, Independence and West Finley —
> 60 districts where there are now 36 precincts. The remaining 53 municipalities
> carry identical counts and district numbers in both.
>
> So either of these would answer it, and the second may be less work than the first:
>
> 1. **The current layer**, by whichever route is easiest for you —
>    - refreshing the PASDA layer as the successor to the 202207 one (the county
>      already publishes there, so this serves everyone who comes looking, not only
>      me, and costs one upload);
>    - sharing `Elections_Precincts` publicly in the county's ArcGIS organization,
>      as the web map that consumes it already is; or
>    - sending me an extract — shapefile, file geodatabase or GeoJSON, whatever is
>      least trouble.
> 2. **A crosswalk instead of geometry**: a list of which 2022 districts make up each
>    of the 36 consolidated precincts, plus confirmation that the other 53
>    municipalities' boundaries were not redrawn. That lets me build the current map
>    by dissolving the layer the county has already published, and it is a table
>    rather than a GIS deliverable.
>
> On the layer, the one attribute that matters beyond the geometry is the precinct
> name or code **as it appears in election reporting**, so the polygons join the
> returns without my guessing at the correspondence. If the layer carries both a
> name and a reporting number, both would help.
>
> If the county uses a data-sharing agreement or recovers staff time for requests
> like this, I am glad to sign it or pay it. The data is for non-commercial research
> and will carry the county's attribution wherever it appears. I am in no hurry — if
> this is easier to look at once the canvass and certification are behind you, that
> suits me.
>
> Thank you for your time.
>
> [name]
> [affiliation]
> [email] · [phone]

---

## 2. Formal Right-to-Know request (only if §1 goes unanswered)

Washington County routes RTKL requests through the Chief Clerk:

Cynthia Griffin, Chief Clerk — 95 West Beau Street, Suite 605, Washington, PA 15301
724-228-6915
Web form: https://apps.docusign.com/webforms/us/e9ef3ac01d292d1668e822e4f2370457
County policy: https://cms.washingtoncopa.gov/uploads/resolution_98_00_b46a395e02.pdf

Give the informal ask two or three weeks first. A GIS office that would have sent
the file for the asking rarely enjoys receiving a statute instead, and the RTKL's
five-business-day clock invites a thirty-day extension rather than a file.

> **Records requested:** The county's current election precinct boundary GIS layer —
> the 156 precincts in effect for the November 3, 2026 general election — in its
> native digital format (shapefile, file geodatabase or GeoJSON), including the
> attribute fields carrying each precinct's name and its identifier as used in
> election reporting.
>
> This is the layer published by the county's ArcGIS feature service
> `Elections_Precincts` (organization `LgK9DpUhNjdU0HLy`), which the county's own
> public "Elections Precinct Map" application consumes.
>
> **Format preferred:** electronic delivery, by email or download link. No paper
> copies are requested.
>
> I am willing to pay reasonable duplication or staff-time fees; please notify me in
> advance if they will exceed $25.

Two notes if it comes to this. A GIS layer is a public record under the RTKL and the
Office of Open Records has held as much repeatedly, but agencies do sometimes claim
the file is exempt commercial property, or offer a PDF map instead. If a PDF
arrives, say plainly that a raster map does not answer a request for the layer. If
the county cites a license or cost-recovery policy, ask for the policy in writing —
the RTKL allows duplication fees, not licensing conditions on public records.

---

## 3. Phone script

For 724-250-4652. The point of the call is an email address and a yes-or-no.

> "Hi — I'm doing election research and I'm looking for the county's current precinct
> boundary layer, the 156 precincts. I found your Elections Precinct Map online, but
> the layer underneath it needs a token, and the copy on PASDA is the older 180
> districts from before the county consolidated. Is there a current version I could
> get, or someone I should send a short request to?"

If they ask why the old one will not do: the precincts were not simply renumbered,
they were recombined — Donora went from districts 1, 2, 4, 5 and 7 to 1 and 2 — so
there is no way to relabel the 2022 file into the current map without knowing which
old districts were merged.

If they offer a PDF map or the polling-place list, the thing to say is that what is
needed is the boundary file or the merge list, not a picture or the names.

---

## Found while tracking down these contacts

The county's elections page links a polling-place list dated for this election:
`https://cms.washingtoncopa.gov/uploads/11_3_26_Washington_County_Polling_Locations_bd015faa2a.pdf`

It is the county's own authoritative list of the current 156 precinct names, and it
matches the 156 in the results exactly — 155 identically, plus `WASHINGTON 8W 1`
against the results' `WASHINGTON 8W`, the lone-district trailing "1" that
`check_geo_join.py`'s `sole` pass already handles. That confirms the precinct names
in the returns are the county's own current names, and it is the crosswalk to check
any layer the county sends against.

Snapshotted, since the CMS filename is a hash a future upload will not preserve:
`snapshots/Washington_bd015faa2a_precincts.pdf.gz`
