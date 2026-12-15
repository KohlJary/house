# Sharing the house directly with one person

This is for sending the house to one person directly, like the people reading a job
application. It isn't for posting anywhere. Each recipient gets a bundle with their own
Anthropic key already in `house.env`, so `./house up` just runs for them.

## Before each share (in the Claude Console, by hand)

1. Use a workspace made for shares. **Don't use the default workspace.** Anthropic's
   docs say a spend limit on the default workspace might not count or stop some usage.
2. Give that workspace a monthly spend limit, on the Console's spend-limits page. The docs
   say a workspace's spending can be capped. They don't say what happens to requests
   once the limit is reached, so test that once before relying on it.
3. Make a key in that workspace, named for the recipient (for example `share-ada`), and
   save it in an env file as `ANTHROPIC_API_KEY=...`.

The Admin API can't create keys, which is why this step is by hand. It can deactivate
keys, but this tool doesn't use it.

## Bundle, track, revoke

```bash
tools/share bundle "Ada at Example Co" --key-from ada.env --key-name share-ada --cap 20
tools/share list
tools/share revoke "Ada at Example Co"   # then deactivate share-ada in the Console
```

- The bundle is the house at the current commit (`git archive`) plus `house/house.env`,
  which holds their key and a note saying who it's for. Both are mode 600. It lands in
  `~/house-shares/`.
- It refuses the key the house runs on, and the key in your shell. It also refuses a
  key already given to someone else, and a second open share for the same person.
- The ledger (`~/.local/share/house-shares/shares.json`) records the recipient, the key's
  name, the cap and the dates. It keeps a short hash of each key, never the key itself.
- If the bundle gets forwarded, it costs at most the cap. The Console's usage
  breakdown by API key shows whether they ran it (the Usage and Cost Analytics API can
  filter by key; its data can lag by up to a day).
