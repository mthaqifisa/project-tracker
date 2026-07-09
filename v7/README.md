# ProjectTracker v7

## What's New in v7
- **Multi-project support** - manage multiple projects, each in its own JSON file under `projects/`
- **Project selector dropdown** at top of sidebar - switch / create / rename / delete projects
- **Improved Forecast Formula** on Dashboard:
  - Optimistic = first start date + ceil(total mandays / number of resources) working days (blockers respected)
  - Pessimistic = latest end date across all assignments
  - Displayed as a RANGE: "Optimistic_date to Pessimistic_date"

## File Structure
```
ProjectTracker/
  app.py
  requirements.txt
  README.md
  projects/
    L8_-_L9_Training.json       <- your initial project
    Q3_2026_Migration.json      <- created later via UI
    .current                    <- tracks selected project
```

## Project Operations (via sidebar dropdown)
- **Switch** - click any project in the dropdown
- **+ New Project** - opens modal, name field + "copy settings from current" checkbox
- **Rename Current** - opens modal, updates both the file name and project_name field
- **Delete Current** - confirms then removes the file (disabled if it's the last project)

## Auto-Migration
- Old `data.json` at root automatically moves into `projects/Default_Project.json` on first run

## All Features
- Multi-project (v7)
- Improved forecast range (v7)
- Settings page for managing scopes/statuses/priorities/people colors (v6)
- Excel export in WBS workplan format (v6)
- JSON export/import (v6)
- Colored badges + left borders by scope (v6)
- Blockers - public holidays etc push end dates (v5)
- Timeline with colored Gantt segments + daily workload + hover sync (v4)
- Sortable + searchable tables (v3)
- Multi-allocation assignments (v2)
- Full CRUD for resources/activities/assignments/blockers
- Auto end-date calc (skips weekends + blockers)
- Dashboard with interactive charts + filters

## Run
```
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000

The L8 - L9 Training project loads by default with full scenario data (5 resources, 24 activities, 24 assignments, 1 blocker).
