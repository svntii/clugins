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
