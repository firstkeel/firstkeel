# Project Structure

## Root

### Important

```mermaid
---
config:
    treeView:
        showIcons: true
    themeVariables:
        treeView:
            labelColor: '#BBBEBF'
            lineColor: '#BBBEBF'
---
treeView-beta
    .devcontainer/ ## Dev environment config
    scripts/ ## Dev scripts for quality assurance
    src/ ## Source code directory
    tests/ ## Test cases for the project
```

### Interesting

```mermaid
---
config:
    treeView:
        showIcons: true
    themeVariables:
        treeView:
            labelColor: '#BBBEBF'
            lineColor: '#BBBEBF'
---
treeView-beta
    scratchpad/ ## Quick, dirty experiments - exempt from every check
    shared_folder/ ## Shared data between host-machine and docker-container
```

### Miscellaneous

## Important Dirs Expanded

### Dev environment config

```mermaid
---
config:
    treeView:
        showIcons: true
    themeVariables:
        treeView:
            labelColor: '#BBBEBF'
            lineColor: '#BBBEBF'
---
treeView-beta
    .devcontainer/ ## Dev-Containers config
        .env
        devcontainer.json
        docker-compose.yml
        Dockerfile
```

## Example Mermaid Tree View

Mermaid only shows icons like `icon(logos:react)` when an icon pack is registered in
JavaScript. Example to install package: `npm install -D @iconify-json/material-symbols`

```mermaid
---
config:
    treeView:
        showIcons: true
---
treeView-beta
    src/
        App.tsx :::highlight icon(logos:react) ## main component
        index.js ## entry point
        styles.css icon(none)
    data/
        model.bin icon(logos:mysql)
    .env ## environment variables
    Dockerfile
    package.json
```
