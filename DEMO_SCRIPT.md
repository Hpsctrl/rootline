# 90-second demo (owner records it)

## Set up before recording

**First frame (0:00 hook, no server needed):** double-click `web/explorer.html`.
It opens already on "Blow My Speakers Up" - the clearance story (39 sources,
unknowns **30 -> 12**) is on screen before you say a word. Click the three
header beats: clearance, the 3-hop chain (Amen, Brother -> A to G, one hop per
second), and the bridge (2 hops). Every view writes `#song=...&a=...&b=...` to
the URL, so a prepared view can be opened directly. Type `amne brother`
(the typo still finds Amen, Brother - ranked search), then click a node: the
amber animated path is its root chain.

From the repo root, start `python server.py`. Keep the browser open at
[Three-hop lineage](http://127.0.0.1:8765/?recording=f63bdca4-79b5-4205-92e1-951eaf8f2809&tab=lineage).
Use a separate terminal tab for the what-if command below. For a terminal-only
walkthrough, run `python -m rootline.demo`.

> Why both? The static explorer proves "one file, double-click, zero install"
> in the first 10 seconds; the live server then shows ranked/hybrid search and
> the interactive tabs. If the server ever flakes mid-recording, the explorer
> alone still carries shots 1-2 and the clearance numbers.

## Shot list

| Time | On screen | Narration / text |
|------|-----------|------------------|
| 0:00-0:10 | **Static explorer hook:** double-click `web/explorer.html`. It boots on "Blow My Speakers Up" - pause on the clearance cards (**39 sources**, **30 -> 12**) - then click the **3-hop chain** beat and let the hops land. | "One file. Double-click. No server, no keys. This is the family tree of a song - and the unknowns a clearance check starts with." |
| 0:10-0:18 | In the explorer, type `amne brother` (with the typo), click Amen, Brother, then click a teal legacy node. | "Start at a 1969 drum break. Even with the typo it finds the record - search is ranked and typo-tolerant, no server. Violet are its sources, teal are the songs that sampled it, and the amber path is the root chain. Click any node to change perspective." |
| 0:18-0:27 | Three-hop lineage page (live server): point to the root path above the graph, click the `Amen, Brother` node and show the graph from the root's perspective. | "Follow any link to change perspective. From the original, you can see the recordings that sampled it." |
| 0:27-0:42 | In Most sampled, click `Think (About It)` and **Set A**, then `Amen, Brother` and **Set B**. Open **Bridge**. | "These two famous breaks meet through another recording. Relate finds the shortest path in two hops." |
| 0:42-1:03 | Click **Try a clearance report**. Highlight 39 sources, 8 artists, 27 songs and **30 -> 12**. Expand **James Brown**, then scroll to the songs card and expand **The Payback** (85 versions). | "A sample has two sides: the recording and the song. Artist credits explain 9 of 39 sources. One more hop to the song explains 27, so only 12 are true unknowns. These are research leads, not permission." |
| 1:03-1:21 | Cut to the terminal. Run the prepared what-if command. | "What changes if we remove this one sample link? Thirty-nine sources becomes thirty-eight. Roll back the Relate transaction, and it's thirty-nine again." |
| 1:21-1:30 | Show `store/rootline.rl` in Explorer or the repo. | "The whole graph is one file. No API keys or internet needed after installation. Rootline, built on Relate by Neo4j." |

## Exact terminal commands

```powershell
# Shot 5: one fewer source in the transaction, then rollback restores it.
python -m rootline.cli whatif --from bccaafb3-83a7-406e-aaf7-a03408122e3c --to 61ef31c0-d65b-4d76-b9bb-80eec6e107de --anchor bccaafb3-83a7-406e-aaf7-a03408122e3c

# Optional alternate shots or checks:
python -m rootline.cli roots f63bdca4-79b5-4205-92e1-951eaf8f2809
python -m rootline.cli bridge 627d6732-e616-41d8-86cd-69d97c2c4d1d 61ef31c0-d65b-4d76-b9bb-80eec6e107de
python -m rootline.cli clearance bccaafb3-83a7-406e-aaf7-a03408122e3c --list
python -m rootline.cli stats

# Optional agent shot (keyless): the same store answering over Relate's MCP server.
python -m rootline.agent
```

- Agent shot (optional, about 10 s; swap it in for part of the 1:21 closing shot
  if time allows): run `python -m rootline.agent` and highlight
  `connected: relate-mcp 1.5.0`, the same **39 / 9 / 30** answer, and
  `refused` for the agent's write. Narration: "The same file is also context
  for AI agents, through Relate's built-in MCP server, read-only."

- Root path: `Amen, Brother` -> `Bust That Groove` -> `Afro Connections at a Hi 5 (In the Eyes of the Hoodlum)` -> `A to G`.
- Bridge: `Think (About It)` ~ `IS MASHCORE A GOOD WAY TO GET LAID???` ~ `Amen, Brother`.
- In the clearance report, James Brown's two recorded credits are `Funky Drummer` and `The Payback`.
- The songs card lists 27 underlying songs; the top three are `Shake It Off` (86 versions), `The Payback` (85) and `Party Rock Anthem` (77).
- Use short captions: **3 hops back**, **unknowns 30 -> 12 with one more hop**, **38 after cut / 39 restored**. Use narration rather than unlicensed clips.
