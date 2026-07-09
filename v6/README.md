# ProjectTracker v6

## What's New in v6
- **NEW Settings page** - manage all dropdown values + colors via UI (no more editing code!)
- **NEW Excel Export** - download your work plan in the standard WBS/Task/Plan/Actual format
- **JSON Backup & Restore** - export full data.json, import to restore
- **Live color updates** - change scope colors, see badges + Gantt update instantly
- **Per-person color picker** - assign each team member their own color for Timeline charts
- **Colored row borders** - left-border on Activities/Assignments tables matches scope color for easy visual grouping

## Sidebar
```
Dashboard | Timeline | Resources | Activities | Assignments | Blockers
---
Settings
```

## Settings Tabs

### Scopes
- Editable name + color picker per scope
- Add/delete with safety check (can't delete if activities use it)
- Live preview of badge color

### Statuses
- Add/edit/delete activity status options (Not Started, In Progress, Done, Blocked, or your custom)
- Safety check prevents deleting in-use statuses

### Priorities
- Same as statuses (Low/Medium/High/Critical/Urgent etc.)

### People Colors
- Color picker for each team member
- Used in Timeline Gantt segments + daily workload chart

### Backup & Export
- Export to Excel (workplan format with WBS/Task/Resource/Budget/Plan/Actual)
- Export JSON (full backup of all data)
- Import JSON (replace current data)

## Run
```
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000

## Auto-Migration
If you drop your v5 data.json in, the app auto-adds default settings on first load.

## All Features (v1 -> v6)
- Resources / Activities / Assignments / Blockers (full CRUD)
- Multi-resource allocation per assignment
- Sortable + searchable tables
- Dashboard with 4 interactive charts + filters
- Timeline with colored Gantt segments + daily workload + blocker bands
- Auto end-date calc (skips weekends + blockers)
- **NEW: Settings page - manage dropdowns + colors without touching code**
- **NEW: Excel export in standard workplan format**
