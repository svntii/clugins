# clugins

Claude plugins and skills built with Claude.

## Layout

```
.claude-plugin/marketplace.json        # lists every plugin in this repo
plugins/<plugin>/.claude-plugin/plugin.json
plugins/<plugin>/skills/<skill>/SKILL.md
```

## Install

```
/plugin marketplace add svntii/clugins
/plugin install real-estate-tracker@clugins
```

## Plugins

| Plugin | Skills |
|---|---|
| `real-estate-tracker` | `tracker-agent-api`: how agents read and write the deal and auction trackers, with a schema, write validation, a run log and evals. |

## Adding a plugin or skill

1. New skill in an existing plugin: add `plugins/<plugin>/skills/<skill>/SKILL.md` with `name` and `description` frontmatter, then bump `version` in that plugin's `plugin.json`.
2. New plugin: create `plugins/<plugin>/.claude-plugin/plugin.json` (`name`, `version`, `description`, `author`) and its `skills/` folder, then add an entry to `.claude-plugin/marketplace.json` with `"source": "./plugins/<plugin>"`.
3. Check it before opening a PR:

```
claude plugin validate .
claude plugin validate plugins/<plugin>
```

4. Add a row to the Plugins table above.

Users pick up changes with `/plugin marketplace update clugins`.
