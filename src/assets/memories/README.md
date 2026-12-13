# Memories: where the photos go

Drop the photos into these folders (jpg, jpeg, png or webp). The site
resizes them when it is built, so the originals can stay full size.
Nothing has to be listed anywhere; an empty folder simply shows
placeholders on the Memories page.

```
team/                  header.jpg is the big photo at the top of the page.
                       Every other photo here is a team picture and appears
                       under "Teams Through the Years" (newest file name
                       first), e.g. team_2025.jpg, team_2026.jpg.
winners/               one portrait per round winner, named
                       <season>-round-<n>.jpg   e.g. 2025-round-8.jpg
                       (no photo -> the winner's avatar is shown)
seasons/2024/          the season's photos (an album per season;
seasons/2025/          create a folder for a new season, e.g. seasons/2027/)
seasons/2026/
then-and-now/started/  how it started (paper, few boards)
then-and-now/now/      how it is now (many boards, light rings, the website)
```

Photos in a folder are shown in file-name order, so start the names with
the date (2025-03-22-prize.jpg).

Texts, captions and the YouTube videos live in `memories.json` next to
this file.

## Videos

In `memories.json`, fill an entry of `videos` with the YouTube id (the
part after `v=` in the address), a title, a caption, and the `season`
and `round` it belongs to (a link to that round is shown). An entry
with an empty `youtube` shows an empty "Video coming soon" slot.

## Captions

Optional: `"captions": { "seasons/2025/2025-03-22-prize.jpg": "The prize" }`
in `memories.json` shows a caption on hover and in the full-size view.
