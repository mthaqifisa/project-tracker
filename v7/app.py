"""ProjectTracker v7 - Multi-project + new forecast formula."""
from flask import Flask, request, redirect, url_for, render_template_string, jsonify, flash, send_file
from datetime import date, datetime, timedelta
from html import escape
import json, os, uuid, io, re, math, shutil as sh

app = Flask(__name__)
app.secret_key = "change-me"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECTS_DIR = os.path.join(BASE_DIR, "projects")
CURRENT_FILE = os.path.join(PROJECTS_DIR, ".current")
LEGACY_DATA = os.path.join(BASE_DIR, "data.json")

DEFAULT_PALETTE = ["#3b82f6","#ef4444","#10b981","#f59e0b","#8b5cf6","#06b6d4","#ec4899","#f97316","#14b8a6","#a855f7"]

DEFAULT_SETTINGS = {
    "scopes":[
        {"name":"Capability Analysis","color":"#3b82f6"},
        {"name":"Gap Analysis","color":"#8b5cf6"},
        {"name":"Gap Implementation","color":"#f59e0b"},
        {"name":"Test","color":"#ef4444"},
        {"name":"Roll Out","color":"#10b981"},
        {"name":"Analytics","color":"#06b6d4"},
    ],
    "statuses":["Not Started","In Progress","Done","Blocked"],
    "priorities":["Low","Medium","High"],
    "person_colors":[],
}

def slugify(name):
    s = name.strip()
    s = re.sub(r"\s+", "_", s)
    s = re.sub(r"[^A-Za-z0-9_\-]", "_", s)
    s = re.sub(r"_+", "_", s).strip("_")
    return s or "Project"

def ensure_projects_dir():
    if not os.path.exists(PROJECTS_DIR):
        os.makedirs(PROJECTS_DIR)
    if os.path.exists(LEGACY_DATA):
        target = os.path.join(PROJECTS_DIR, "Default_Project.json")
        if not os.path.exists(target):
            sh.move(LEGACY_DATA, target)
        if not os.path.exists(CURRENT_FILE):
            with open(CURRENT_FILE, "w") as f: f.write("Default_Project")

def list_projects():
    ensure_projects_dir()
    out = []
    for fn in sorted(os.listdir(PROJECTS_DIR)):
        if fn.startswith(".") or not fn.endswith(".json"): continue
        slug = fn[:-5]; name = slug
        try:
            with open(os.path.join(PROJECTS_DIR, fn), "r", encoding="utf-8") as f:
                name = json.load(f).get("project_name", slug)
        except Exception: pass
        out.append({"slug": slug, "name": name})
    return out

def get_current_slug():
    ensure_projects_dir()
    if os.path.exists(CURRENT_FILE):
        try:
            with open(CURRENT_FILE, "r") as f: slug = f.read().strip()
            if slug and os.path.exists(os.path.join(PROJECTS_DIR, slug + ".json")):
                return slug
        except Exception: pass
    projects = list_projects()
    if projects:
        set_current_slug(projects[0]["slug"])
        return projects[0]["slug"]
    return None

def set_current_slug(slug):
    ensure_projects_dir()
    with open(CURRENT_FILE, "w") as f: f.write(slug)

def get_data_file():
    slug = get_current_slug()
    if slug is None:
        new_slug = "Default_Project"
        path = os.path.join(PROJECTS_DIR, new_slug + ".json")
        d = {"project_name":"Default Project","settings":json.loads(json.dumps(DEFAULT_SETTINGS)),"resources":[],"activities":[],"assignments":[],"blockers":[]}
        with open(path,"w",encoding="utf-8") as f: json.dump(d, f, indent=2)
        set_current_slug(new_slug)
        return path
    return os.path.join(PROJECTS_DIR, slug + ".json")

def get_current_project_name():
    slug = get_current_slug()
    if not slug: return "(no project)"
    try:
        with open(get_data_file(), "r", encoding="utf-8") as f:
            return json.load(f).get("project_name", slug)
    except Exception: return slug

def is_blocked(d, bls):
    for b in bls or []:
        bs = datetime.fromisoformat(b["start_date"]).date()
        be = datetime.fromisoformat(b["end_date"]).date()
        if bs <= d <= be: return True
    return False

def add_working_days(start, mandays, blockers=None):
    bls = blockers or []
    if isinstance(start, str): start = datetime.fromisoformat(start).date()
    if mandays <= 0: return start
    while start.weekday() >= 5 or is_blocked(start, bls):
        start += timedelta(days=1)
    span = int(mandays) if mandays == int(mandays) else int(mandays) + 1
    d = start; added = 0
    while added < span - 1:
        d += timedelta(days=1)
        if d.weekday() < 5 and not is_blocked(d, bls): added += 1
    return d

def working_days_between(start, end, bls=None):
    if isinstance(start, str): start = datetime.fromisoformat(start).date()
    if isinstance(end, str): end = datetime.fromisoformat(end).date()
    days = []; d = start
    while d <= end:
        if d.weekday() < 5 and not is_blocked(d, bls): days.append(d)
        d += timedelta(days=1)
    return days

def migrate_if_needed(data):
    changed = False
    if "blockers" not in data: data["blockers"] = []; changed = True
    if "project_name" not in data: data["project_name"] = "Untitled Project"; changed = True
    if "settings" not in data:
        data["settings"] = json.loads(json.dumps(DEFAULT_SETTINGS))
        for i, r in enumerate(sorted(data.get("resources",[]), key=lambda x:x["name"])):
            data["settings"]["person_colors"].append({"resource_id":r["id"],"color":DEFAULT_PALETTE[i%len(DEFAULT_PALETTE)]})
        changed = True
    else:
        for k, v in DEFAULT_SETTINGS.items():
            if k not in data["settings"]:
                data["settings"][k] = json.loads(json.dumps(v)); changed = True
    existing = {p["resource_id"] for p in data["settings"].get("person_colors",[])}
    for r in data.get("resources",[]):
        if r["id"] not in existing:
            data["settings"]["person_colors"].append({"resource_id":r["id"],"color":DEFAULT_PALETTE[len(data["settings"]["person_colors"])%len(DEFAULT_PALETTE)]})
            changed = True
    for a in data.get("assignments", []):
        if "allocations" not in a:
            a["allocations"] = [{"resource_id": a.get("resource_id",""),"mandays": a.get("mandays",1),"start_date": a.get("start_date", date.today().isoformat()),"end_date": a.get("end_date", date.today().isoformat())}]
            for k in ("resource_id","mandays","start_date","end_date"): a.pop(k, None)
            changed = True
    return changed

def load_data():
    path = get_data_file()
    if not os.path.exists(path):
        d = {"project_name":"Untitled Project","settings":json.loads(json.dumps(DEFAULT_SETTINGS)),"resources":[],"activities":[],"assignments":[],"blockers":[]}
        save_data(d); return d
    with open(path,"r",encoding="utf-8") as f: data = json.load(f)
    if migrate_if_needed(data): save_data(data)
    return data

def save_data(data):
    with open(get_data_file(),"w",encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)

def find(items, _id):
    return next((x for x in items if x["id"]==_id), None)

def get_scopes(data): return [s["name"] for s in data.get("settings",{}).get("scopes",[])]
def get_scope_colors(data): return {s["name"]: s["color"] for s in data.get("settings",{}).get("scopes",[])}
def get_statuses(data): return list(data.get("settings",{}).get("statuses",[]))
def get_priorities(data): return list(data.get("settings",{}).get("priorities",[]))
def get_person_colors_map(data): return {p["resource_id"]: p["color"] for p in data.get("settings",{}).get("person_colors",[])}

def recalculate_all_end_dates(data):
    bls = data.get("blockers", [])
    for s in data["assignments"]:
        for al in s.get("allocations", []):
            sd = datetime.fromisoformat(al["start_date"]).date()
            al["end_date"] = add_working_days(sd, al["mandays"], bls).isoformat()

def flatten_allocations(data):
    am = {a["id"]:a for a in data["activities"]}
    rm = {r["id"]:r for r in data["resources"]}
    flat = []
    for s in data["assignments"]:
        act = am.get(s["activity_id"])
        if not act: continue
        for al in s.get("allocations", []):
            res = rm.get(al["resource_id"])
            if not res: continue
            flat.append({"assignment_id":s["id"],"activity_id":s["activity_id"],"activity_name":act["name"],"scope":act["scope"],"status":act["status"],"pct_complete":act["pct_complete"],"resource_id":al["resource_id"],"resource_name":res["name"],"mandays":al["mandays"],"start_date":al["start_date"],"end_date":al["end_date"]})
    return flat

def compute_forecast(data, items=None):
    if items is None: items = flatten_allocations(data)
    if not items: return {"optimistic":"-","pessimistic":"-","total_md":0,"num_resources":0,"duration_md":0,"first_start":"-"}
    total_md = sum(x["mandays"] for x in items)
    num_resources = len({x["resource_id"] for x in items})
    if num_resources == 0: return {"optimistic":"-","pessimistic":"-","total_md":total_md,"num_resources":0,"duration_md":0,"first_start":"-"}
    first_start = min(datetime.fromisoformat(x["start_date"]).date() for x in items)
    max_end = max(datetime.fromisoformat(x["end_date"]).date() for x in items)
    duration_md = math.ceil(total_md / num_resources)
    bls = data.get("blockers", [])
    optimistic = add_working_days(first_start, duration_md, bls)
    return {"optimistic":optimistic.isoformat(),"pessimistic":max_end.isoformat(),"total_md":total_md,"num_resources":num_resources,"duration_md":duration_md,"first_start":first_start.isoformat()}

BASE = """
<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><title>ProjectTracker - {{ project_name }}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.2/font/bootstrap-icons.css" rel="stylesheet">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/simple-datatables@9.0.3/dist/style.css">
<script src="https://cdn.plot.ly/plotly-2.27.0.min.js"></script>
<style>
  body { background:#f5f7fb; }
  .sidebar { background:#1f2937; min-height:100vh; color:#cbd5e1; padding:20px 0; position:sticky; top:0; }
  .sidebar a { color:#cbd5e1; display:block; padding:12px 22px; text-decoration:none; border-left:3px solid transparent; }
  .sidebar a:hover, .sidebar a.active { background:#111827; color:#fff; border-left-color:#3b82f6; }
  .sidebar .brand { color:#fff; padding:0 22px 20px; font-weight:700; font-size:20px; border-bottom:1px solid #374151; margin-bottom:10px; }
  .sidebar .divider { border-top:1px solid #374151; margin:10px 0; }
  .project-pill { margin:0 12px 14px 12px; background:#374151; border-radius:10px; padding:10px 12px; cursor:pointer; transition:background .15s; }
  .project-pill:hover { background:#4b5563; }
  .project-pill .label { color:#9ca3af; font-size:10px; text-transform:uppercase; letter-spacing:.5px; }
  .project-pill .name { color:#fff; font-weight:600; font-size:14px; word-break:break-word; }
  .card-kpi { border:0; border-radius:14px; box-shadow:0 2px 6px rgba(0,0,0,.05); }
  .card-kpi .label { color:#6b7280; font-size:12px; text-transform:uppercase; letter-spacing:.5px; }
  .card-kpi .value { font-size:26px; font-weight:700; color:#111827; }
  .chart-card { background:#fff; border-radius:14px; padding:18px; box-shadow:0 2px 6px rgba(0,0,0,.05); margin-bottom:20px; }
  h2.page-title { font-weight:700; color:#111827; margin-bottom:20px; }
  .badge-scope { font-size:11px; color:#fff !important; }
  table th { background:#f1f5f9; }
  .alloc-row { background:#f8fafc; border-radius:10px; padding:12px; margin-bottom:10px; border:1px solid #e5e7eb; }
  .alloc-list .alloc-item { padding:4px 0; border-bottom:1px dashed #e5e7eb; font-size:13px; }
  .alloc-list .alloc-item:last-child { border-bottom:0; }
  .scope-row { border-left:4px solid #e5e7eb !important; }
  .datatable-wrapper { font-size: 14px; }
  .datatable-top, .datatable-bottom { padding: 8px 0; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
  .datatable-search input { border: 1px solid #d1d5db; border-radius: 8px; padding: 6px 12px; font-size: 14px; min-width: 220px; }
  .datatable-selector { border: 1px solid #d1d5db; border-radius: 8px; padding: 4px 8px; font-size: 13px; }
  .datatable-pagination ul { display: flex; gap: 4px; list-style: none; padding: 0; margin: 0; }
  .datatable-pagination li a { padding: 4px 10px; border: 1px solid #e5e7eb; border-radius: 6px; text-decoration: none; color: #374151; font-size: 13px; display:inline-block; }
  .datatable-pagination li.datatable-active a { background: #3b82f6; color: #fff; border-color: #3b82f6; }
  .datatable-pagination li.datatable-disabled a { color: #9ca3af; pointer-events: none; opacity:0.5; }
  .datatable-info { color:#6b7280; font-size:12px; }
  .blocker-badge { background:#fee2e2; color:#991b1b; padding:2px 8px; border-radius:6px; font-size:11px; font-weight:600; }
  .nav-tabs .nav-link { color:#6b7280; }
  .nav-tabs .nav-link.active { font-weight:600; }
</style></head><body>
<div class="container-fluid"><div class="row">
<nav class="col-md-2 sidebar">
  <div class="brand"><i class="bi bi-kanban"></i> ProjectTracker</div>

  <!-- Project Pill (dropdown trigger) -->
  <div class="dropdown">
    <div class="project-pill" data-bs-toggle="dropdown" aria-expanded="false">
      <div class="label"><i class="bi bi-folder2-open"></i> Project</div>
      <div class="name">{{ project_name }} <i class="bi bi-caret-down-fill" style="font-size:10px;float:right;margin-top:4px"></i></div>
    </div>
    <ul class="dropdown-menu" style="min-width:240px">
      {% for p in projects %}
        <li><a class="dropdown-item {% if p.slug == current_slug %}active{% endif %}" href="{{ url_for('switch_project', slug=p.slug) }}">
          <i class="bi bi-folder"></i> {{ p.name }}
        </a></li>
      {% endfor %}
      <li><hr class="dropdown-divider"></li>
      <li><a class="dropdown-item" href="#" data-bs-toggle="modal" data-bs-target="#newProjectModal"><i class="bi bi-plus-circle text-success"></i> New Project</a></li>
      <li><a class="dropdown-item" href="#" data-bs-toggle="modal" data-bs-target="#renameProjectModal"><i class="bi bi-pencil"></i> Rename Current</a></li>
      <li>
        <form method="post" action="{{ url_for('project_delete') }}" onsubmit="return confirm('DELETE the project file for {{ project_name }}? This cannot be undone.');" class="m-0">
          <button class="dropdown-item text-danger {% if projects|length <= 1 %}disabled{% endif %}" {% if projects|length <= 1 %}disabled{% endif %} type="submit"><i class="bi bi-trash"></i> Delete Current</button>
        </form>
      </li>
    </ul>
  </div>

  <a href="{{ url_for('dashboard') }}"   class="{{ 'active' if active=='dashboard' }}"><i class="bi bi-speedometer2"></i> Dashboard</a>
  <a href="{{ url_for('timeline') }}"    class="{{ 'active' if active=='timeline' }}"><i class="bi bi-calendar-week"></i> Timeline</a>
  <a href="{{ url_for('resources') }}"   class="{{ 'active' if active=='resources' }}"><i class="bi bi-people"></i> Resources</a>
  <a href="{{ url_for('activities') }}"  class="{{ 'active' if active=='activities' }}"><i class="bi bi-list-task"></i> Activities</a>
  <a href="{{ url_for('assignments') }}" class="{{ 'active' if active=='assignments' }}"><i class="bi bi-diagram-3"></i> Assignments</a>
  <a href="{{ url_for('blockers') }}"    class="{{ 'active' if active=='blockers' }}"><i class="bi bi-sign-stop"></i> Blockers</a>
  <div class="divider"></div>
  <a href="{{ url_for('settings_page') }}" class="{{ 'active' if active=='settings' }}"><i class="bi bi-gear"></i> Settings</a>
</nav>
<main class="col-md-10 py-4 px-4">
{% with msgs = get_flashed_messages(with_categories=true) %}{% for cat,m in msgs %}
<div class="alert alert-{{cat}} alert-dismissible fade show">{{m}}<button class="btn-close" data-bs-dismiss="alert"></button></div>
{% endfor %}{% endwith %}
{{ body|safe }}
</main></div></div>

<!-- New Project Modal -->
<div class="modal fade" id="newProjectModal" tabindex="-1">
  <div class="modal-dialog"><div class="modal-content">
    <form method="post" action="{{ url_for('project_new') }}">
      <div class="modal-header">
        <h5 class="modal-title"><i class="bi bi-folder-plus text-success"></i> New Project</h5>
        <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
      </div>
      <div class="modal-body">
        <div class="mb-3">
          <label class="form-label">Project Name *</label>
          <input required class="form-control" name="name" placeholder="e.g. Q3 2026 Migration">
          <small class="text-muted">JSON file will be named after this (e.g. <code>Q3_2026_Migration.json</code>)</small>
        </div>
        <div class="form-check">
          <input class="form-check-input" type="checkbox" name="copy_settings" value="1" checked id="copySettings">
          <label class="form-check-label" for="copySettings">Copy settings (scopes, statuses, priorities, people colors) from current project</label>
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">Cancel</button>
        <button class="btn btn-success" type="submit"><i class="bi bi-plus-lg"></i> Create</button>
      </div>
    </form>
  </div></div>
</div>

<!-- Rename Project Modal -->
<div class="modal fade" id="renameProjectModal" tabindex="-1">
  <div class="modal-dialog"><div class="modal-content">
    <form method="post" action="{{ url_for('project_rename') }}">
      <div class="modal-header">
        <h5 class="modal-title"><i class="bi bi-pencil text-primary"></i> Rename Project</h5>
        <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
      </div>
      <div class="modal-body">
        <label class="form-label">New Name *</label>
        <input required class="form-control" name="new_name" value="{{ project_name }}">
        <small class="text-muted">JSON file will also be renamed to match.</small>
      </div>
      <div class="modal-footer">
        <button class="btn btn-outline-secondary" type="button" data-bs-dismiss="modal">Cancel</button>
        <button class="btn btn-primary" type="submit"><i class="bi bi-save"></i> Rename</button>
      </div>
    </form>
  </div></div>
</div>

<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/js/bootstrap.bundle.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/simple-datatables@9.0.3/dist/umd/simple-datatables.js"></script>
<script>
document.addEventListener('DOMContentLoaded', function() {
  document.querySelectorAll('table.sortable-table').forEach(function(tbl) {
    try {
      new simpleDatatables.DataTable(tbl, {
        searchable: true, sortable: true, paging: true, perPage: 25,
        perPageSelect: [10, 25, 50, 100, ['All', -1]],
        labels: {placeholder:'Search...', perPage:'rows per page', noRows:'No matching records', info:'Showing {start} to {end} of {rows} entries'}
      });
    } catch(e) { console.warn('table init failed', e); }
  });
});
</script>
</body></html>
"""

def render(body_html, active=""):
    return render_template_string(BASE, body=body_html, active=active,
        project_name=get_current_project_name(),
        projects=list_projects(), current_slug=get_current_slug())

# ===== PROJECT ROUTES =====
@app.route("/switch/<slug>")
def switch_project(slug):
    path = os.path.join(PROJECTS_DIR, slug + ".json")
    if os.path.exists(path):
        set_current_slug(slug)
        flash(f"Switched to project: {slug.replace('_',' ')}", "info")
    else:
        flash("Project not found.", "danger")
    return redirect(url_for("dashboard"))

@app.route("/projects/new", methods=["POST"])
def project_new():
    name = request.form.get("name","").strip()
    if not name:
        flash("Name required.","danger"); return redirect(request.referrer or url_for("dashboard"))
    slug = slugify(name)
    path = os.path.join(PROJECTS_DIR, slug + ".json")
    if os.path.exists(path):
        flash(f"Project '{slug}' already exists.","warning")
        return redirect(request.referrer or url_for("dashboard"))
    # Build new project data
    if request.form.get("copy_settings"):
        current = load_data()
        new_settings = json.loads(json.dumps(current.get("settings", DEFAULT_SETTINGS)))
        # Don't copy person_colors since resources will be different
        new_settings["person_colors"] = []
    else:
        new_settings = json.loads(json.dumps(DEFAULT_SETTINGS))
    new_data = {"project_name": name, "settings": new_settings, "resources": [], "activities": [], "assignments": [], "blockers": []}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(new_data, f, indent=2)
    set_current_slug(slug)
    flash(f"Project '{name}' created and selected.","success")
    return redirect(url_for("dashboard"))

@app.route("/projects/rename", methods=["POST"])
def project_rename():
    new_name = request.form.get("new_name","").strip()
    if not new_name:
        flash("Name required.","danger"); return redirect(request.referrer or url_for("dashboard"))
    new_slug = slugify(new_name)
    old_slug = get_current_slug()
    if not old_slug:
        flash("No current project.","danger"); return redirect(url_for("dashboard"))
    old_path = os.path.join(PROJECTS_DIR, old_slug + ".json")
    new_path = os.path.join(PROJECTS_DIR, new_slug + ".json")
    if new_slug != old_slug and os.path.exists(new_path):
        flash(f"A project with slug '{new_slug}' already exists.","warning")
        return redirect(request.referrer or url_for("dashboard"))
    # Update project_name field
    data = load_data()
    data["project_name"] = new_name
    with open(old_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, default=str)
    # Rename file if slug changes
    if new_slug != old_slug:
        sh.move(old_path, new_path)
        set_current_slug(new_slug)
    flash(f"Project renamed to '{new_name}'.","success")
    return redirect(url_for("dashboard"))

@app.route("/projects/delete", methods=["POST"])
def project_delete():
    projects = list_projects()
    if len(projects) <= 1:
        flash("Cannot delete the only project. Create another first.","warning")
        return redirect(request.referrer or url_for("dashboard"))
    slug = get_current_slug()
    if not slug:
        return redirect(url_for("dashboard"))
    path = os.path.join(PROJECTS_DIR, slug + ".json")
    if os.path.exists(path):
        os.remove(path)
    # Switch to first remaining
    remaining = list_projects()
    if remaining:
        set_current_slug(remaining[0]["slug"])
    flash(f"Project '{slug}' deleted.","warning")
    return redirect(url_for("dashboard"))

# ===== RESOURCES =====
@app.route("/resources")
def resources():
    data = load_data(); rows = ""
    for r in data["resources"]:
        rows += f"""<tr>
          <td>{escape(r['name'])}</td><td>{escape(r['location'])}</td><td>{escape(r['timezone'])}</td>
          <td>{escape(r['skills'])}</td><td>{escape(r['interests'])}</td><td>{escape(r['remarks'])}</td>
          <td class="text-end">
            <a class="btn btn-sm btn-outline-primary" href="{url_for('resource_edit',rid=r['id'])}"><i class="bi bi-pencil"></i></a>
            <form method="post" action="{url_for('resource_delete',rid=r['id'])}" class="d-inline" onsubmit="return confirm('Delete?')">
              <button class="btn btn-sm btn-outline-danger"><i class="bi bi-trash"></i></button>
            </form>
          </td></tr>"""
    body = f"""
    <div class="d-flex justify-content-between align-items-center mb-3">
      <h2 class="page-title">Resources</h2>
      <a class="btn btn-primary" href="{url_for('resource_new')}"><i class="bi bi-plus-lg"></i> New Resource</a>
    </div>
    <div class="chart-card">
      <table class="sortable-table table table-hover align-middle">
        <thead><tr><th>Name</th><th>Location</th><th>Timezone</th><th>Skills</th><th>Interests</th><th>Remarks</th><th data-sortable="false"></th></tr></thead>
        <tbody>{rows or '<tr><td colspan=7 class=text-center>No resources.</td></tr>'}</tbody>
      </table>
    </div>"""
    return render(body, "resources")

def resource_form(r=None):
    r = r or {"name":"","location":"","timezone":"","skills":"","interests":"","remarks":""}
    title = "Edit Resource" if r.get("id") else "New Resource"
    action = url_for('resource_edit', rid=r['id']) if r.get('id') else url_for('resource_new')
    return f"""
    <h2 class="page-title">{title}</h2>
    <div class="chart-card"><form method="post" action="{action}">
      <div class="row g-3">
        <div class="col-md-6"><label class="form-label">Name *</label><input required class="form-control" name="name" value="{escape(r['name'])}"></div>
        <div class="col-md-6"><label class="form-label">Office Location</label><input class="form-control" name="location" value="{escape(r['location'])}"></div>
        <div class="col-md-6"><label class="form-label">Timezone</label><input class="form-control" name="timezone" value="{escape(r['timezone'])}"></div>
        <div class="col-md-6"><label class="form-label">Skills</label><input class="form-control" name="skills" value="{escape(r['skills'])}"></div>
        <div class="col-md-6"><label class="form-label">Interests</label><input class="form-control" name="interests" value="{escape(r['interests'])}"></div>
        <div class="col-md-12"><label class="form-label">Remarks</label><textarea class="form-control" name="remarks" rows="3">{escape(r['remarks'])}</textarea></div>
      </div>
      <div class="mt-3"><button class="btn btn-primary">Save</button> <a class="btn btn-outline-secondary" href="{url_for('resources')}">Cancel</a></div>
    </form></div>"""

@app.route("/resources/new", methods=["GET","POST"])
def resource_new():
    if request.method == "POST":
        data = load_data()
        new_id = str(uuid.uuid4())
        data["resources"].append({
            "id": new_id, "name": request.form["name"].strip(),
            "location": request.form.get("location","").strip(),
            "timezone": request.form.get("timezone","").strip(),
            "skills": request.form.get("skills","").strip(),
            "interests": request.form.get("interests","").strip(),
            "remarks": request.form.get("remarks","").strip(),
        })
        idx = len(data["settings"]["person_colors"])
        data["settings"]["person_colors"].append({"resource_id":new_id,"color":DEFAULT_PALETTE[idx%len(DEFAULT_PALETTE)]})
        save_data(data); flash("Resource added.","success")
        return redirect(url_for("resources"))
    return render(resource_form(), "resources")

@app.route("/resources/<rid>/edit", methods=["GET","POST"])
def resource_edit(rid):
    data = load_data(); r = find(data["resources"], rid)
    if not r: flash("Not found.","danger"); return redirect(url_for("resources"))
    if request.method == "POST":
        r.update({"name": request.form["name"].strip(),"location": request.form.get("location","").strip(),
            "timezone": request.form.get("timezone","").strip(),"skills": request.form.get("skills","").strip(),
            "interests": request.form.get("interests","").strip(),"remarks": request.form.get("remarks","").strip()})
        save_data(data); flash("Resource updated.","success")
        return redirect(url_for("resources"))
    return render(resource_form(r), "resources")

@app.route("/resources/<rid>/delete", methods=["POST"])
def resource_delete(rid):
    data = load_data()
    data["resources"] = [r for r in data["resources"] if r["id"]!=rid]
    data["settings"]["person_colors"] = [p for p in data["settings"]["person_colors"] if p["resource_id"]!=rid]
    for a in data["assignments"]:
        a["allocations"] = [al for al in a.get("allocations",[]) if al["resource_id"]!=rid]
    data["assignments"] = [a for a in data["assignments"] if a.get("allocations")]
    save_data(data); flash("Resource deleted.","warning")
    return redirect(url_for("resources"))

# ===== ACTIVITIES =====
@app.route("/activities")
def activities():
    data = load_data(); sc = get_scope_colors(data); rows = ""
    for a in data["activities"]:
        pct = a['pct_complete']; c = sc.get(a['scope'], '#6b7280')
        rows += f"""<tr class="scope-row" style="border-left-color:{c} !important">
          <td>{escape(a['name'])}</td>
          <td><span class="badge badge-scope" style="background-color:{c}">{escape(a['scope'])}</span></td>
          <td>{escape(a['status'])}</td><td>{escape(a['priority'])}</td>
          <td data-sort="{pct}"><div class="progress" style="height:8px"><div class="progress-bar" style="width:{pct}%;background-color:{c}"></div></div><small>{pct}%</small></td>
          <td>{escape(a['remarks'])}</td>
          <td class="text-end">
            <a class="btn btn-sm btn-outline-primary" href="{url_for('activity_edit',aid=a['id'])}"><i class="bi bi-pencil"></i></a>
            <form method="post" action="{url_for('activity_delete',aid=a['id'])}" class="d-inline" onsubmit="return confirm('Delete?')">
              <button class="btn btn-sm btn-outline-danger"><i class="bi bi-trash"></i></button>
            </form>
          </td></tr>"""
    body = f"""
    <div class="d-flex justify-content-between align-items-center mb-3">
      <h2 class="page-title">Activities</h2>
      <a class="btn btn-primary" href="{url_for('activity_new')}"><i class="bi bi-plus-lg"></i> New Activity</a>
    </div>
    <div class="chart-card">
      <table class="sortable-table table table-hover align-middle">
        <thead><tr><th>Name</th><th>Scope</th><th>Status</th><th>Priority</th><th>% Complete</th><th>Remarks</th><th data-sortable="false"></th></tr></thead>
        <tbody>{rows or '<tr><td colspan=7 class=text-center>No activities.</td></tr>'}</tbody>
      </table>
    </div>"""
    return render(body, "activities")

def activity_form(data, a=None):
    sc = get_scopes(data) or ["General"]
    st = get_statuses(data) or ["Not Started"]
    pr = get_priorities(data) or ["Medium"]
    a = a or {"name":"","scope":sc[0],"status":st[0],"priority":pr[len(pr)//2 if pr else 0],"pct_complete":0,"remarks":""}
    title = "Edit Activity" if a.get("id") else "New Activity"
    action = url_for('activity_edit', aid=a['id']) if a.get('id') else url_for('activity_new')
    opt = lambda lst, cur: "".join(f"<option {'selected' if x==cur else ''}>{escape(x)}</option>" for x in lst)
    return f"""
    <h2 class="page-title">{title}</h2>
    <div class="chart-card"><form method="post" action="{action}">
      <div class="row g-3">
        <div class="col-md-12"><label class="form-label">Activity Name *</label><input required class="form-control" name="name" value="{escape(a['name'])}"></div>
        <div class="col-md-4"><label class="form-label">Scope</label><select class="form-select" name="scope">{opt(sc,a['scope'])}</select></div>
        <div class="col-md-4"><label class="form-label">Status</label><select class="form-select" name="status">{opt(st,a['status'])}</select></div>
        <div class="col-md-4"><label class="form-label">Priority</label><select class="form-select" name="priority">{opt(pr,a['priority'])}</select></div>
        <div class="col-md-4"><label class="form-label">% Complete</label><input type="number" min=0 max=100 class="form-control" name="pct_complete" value="{a['pct_complete']}"></div>
        <div class="col-md-12"><label class="form-label">Remarks</label><textarea class="form-control" name="remarks" rows="3">{escape(a['remarks'])}</textarea></div>
      </div>
      <div class="mt-3"><button class="btn btn-primary">Save</button> <a class="btn btn-outline-secondary" href="{url_for('activities')}">Cancel</a></div>
    </form></div>"""

@app.route("/activities/new", methods=["GET","POST"])
def activity_new():
    data = load_data()
    if request.method == "POST":
        data["activities"].append({"id": str(uuid.uuid4()),"name": request.form["name"].strip(),
            "scope": request.form.get("scope",""),"status": request.form.get("status",""),
            "priority": request.form.get("priority",""),"pct_complete": int(request.form.get("pct_complete") or 0),
            "remarks": request.form.get("remarks","").strip()})
        save_data(data); flash("Activity added.","success")
        return redirect(url_for("activities"))
    return render(activity_form(data), "activities")

@app.route("/activities/<aid>/edit", methods=["GET","POST"])
def activity_edit(aid):
    data = load_data(); a = find(data["activities"], aid)
    if not a: flash("Not found.","danger"); return redirect(url_for("activities"))
    if request.method == "POST":
        a.update({"name": request.form["name"].strip(),"scope": request.form.get("scope",""),
            "status": request.form.get("status",""),"priority": request.form.get("priority",""),
            "pct_complete": int(request.form.get("pct_complete") or 0),"remarks": request.form.get("remarks","").strip()})
        save_data(data); flash("Activity updated.","success")
        return redirect(url_for("activities"))
    return render(activity_form(data, a), "activities")

@app.route("/activities/<aid>/delete", methods=["POST"])
def activity_delete(aid):
    data = load_data()
    data["activities"] = [a for a in data["activities"] if a["id"]!=aid]
    data["assignments"] = [a for a in data["assignments"] if a["activity_id"]!=aid]
    save_data(data); flash("Activity deleted.","warning")
    return redirect(url_for("activities"))

# ===== ASSIGNMENTS =====
@app.route("/assignments")
def assignments():
    data = load_data()
    am = {a["id"]:a for a in data["activities"]}; rm = {r["id"]:r for r in data["resources"]}
    sc = get_scope_colors(data); rows = ""
    for s in data["assignments"]:
        act = am.get(s["activity_id"], {"name":"(deleted)","scope":""})
        c = sc.get(act.get("scope",""), "#6b7280")
        ah = ""; tm = 0
        for al in s.get("allocations", []):
            r = rm.get(al["resource_id"], {"name":"(deleted)"})
            tm += al["mandays"]
            ah += f"<div class='alloc-item'><strong>{escape(r['name'])}</strong> &middot; {al['mandays']} md &middot; {al['start_date']} -> {al['end_date']}</div>"
        rows += f"""<tr class="scope-row" style="border-left-color:{c} !important">
          <td><strong>{escape(act['name'])}</strong><br><span class="badge badge-scope" style="background-color:{c}">{escape(act.get('scope',''))}</span></td>
          <td class="alloc-list">{ah or '<em>none</em>'}</td>
          <td class="text-center" data-sort="{tm}"><span class="badge bg-secondary">{tm} md</span></td>
          <td>{escape(s.get('remarks',''))}</td>
          <td class="text-end">
            <a class="btn btn-sm btn-outline-primary" href="{url_for('assignment_edit',sid=s['id'])}"><i class="bi bi-pencil"></i></a>
            <form method="post" action="{url_for('assignment_delete',sid=s['id'])}" class="d-inline" onsubmit="return confirm('Delete?')">
              <button class="btn btn-sm btn-outline-danger"><i class="bi bi-trash"></i></button>
            </form>
          </td></tr>"""
    body = f"""
    <div class="d-flex justify-content-between align-items-center mb-3">
      <h2 class="page-title">Assignments</h2>
      <a class="btn btn-primary" href="{url_for('assignment_new')}"><i class="bi bi-plus-lg"></i> New Assignment</a>
    </div>
    <div class="chart-card">
      <table class="sortable-table table table-hover align-middle">
        <thead><tr><th style="width:25%">Activity</th><th data-sortable="false">Allocations</th><th class="text-center">Total</th><th>Remarks</th><th data-sortable="false"></th></tr></thead>
        <tbody>{rows or '<tr><td colspan=5 class=text-center>No assignments.</td></tr>'}</tbody>
      </table>
    </div>"""
    return render(body, "assignments")

def _ro(r, sid):
    lab = escape(r['name'])
    if r.get('remarks'): lab += " - " + escape(r['remarks'])
    sel = "selected" if r['id']==sid else ""
    return f"<option value='{r['id']}' {sel}>{lab}</option>"

def assignment_form(data, s=None):
    s = s or {"activity_id":"","remarks":"","allocations":[]}
    title = "Edit Assignment" if s.get("id") else "New Assignment"
    action = url_for('assignment_edit', sid=s['id']) if s.get('id') else url_for('assignment_new')
    ao = "".join(f"<option value='{a['id']}' {'selected' if a['id']==s.get('activity_id') else ''}>{escape(a['name'])} - {escape(a['scope'])} ({escape(a['status'])})</option>" for a in data['activities'])
    allocs = s.get("allocations") or [{"resource_id":"","mandays":1,"start_date":date.today().isoformat(),"end_date":""}]
    ar = ""
    for al in allocs:
        opts = "".join(_ro(r, al.get('resource_id','')) for r in data['resources'])
        ar += f"""<div class="alloc-row" data-alloc>
          <div class="row g-2 align-items-end">
            <div class="col-md-5"><label class="form-label small mb-1">Resource *</label>
              <select required class="form-select form-select-sm" name="resource_id"><option value="">-- choose --</option>{opts}</select></div>
            <div class="col-md-2"><label class="form-label small mb-1">Mandays *</label>
              <input required type="number" min="0.1" step="0.1" class="form-control form-control-sm" name="mandays" value="{al.get('mandays',1)}"></div>
            <div class="col-md-3"><label class="form-label small mb-1">Start Date *</label>
              <input required type="date" class="form-control form-control-sm" name="start_date" value="{al.get('start_date',date.today().isoformat())}"></div>
            <div class="col-md-2 text-end"><button type="button" class="btn btn-sm btn-outline-danger" onclick="removeAlloc(this)"><i class="bi bi-trash"></i> Remove</button></div>
          </div></div>"""
    to = "".join(_ro(r, "") for r in data['resources'])
    tpl = f"""<template id="alloc-template"><div class="alloc-row" data-alloc>
      <div class="row g-2 align-items-end">
        <div class="col-md-5"><label class="form-label small mb-1">Resource *</label>
          <select required class="form-select form-select-sm" name="resource_id"><option value="">-- choose --</option>{to}</select></div>
        <div class="col-md-2"><label class="form-label small mb-1">Mandays *</label>
          <input required type="number" min="0.1" step="0.1" class="form-control form-control-sm" name="mandays" value="1"></div>
        <div class="col-md-3"><label class="form-label small mb-1">Start Date *</label>
          <input required type="date" class="form-control form-control-sm" name="start_date" value="{date.today().isoformat()}"></div>
        <div class="col-md-2 text-end"><button type="button" class="btn btn-sm btn-outline-danger" onclick="removeAlloc(this)"><i class="bi bi-trash"></i> Remove</button></div>
      </div></div></template>"""
    return f"""
    <h2 class="page-title">{title}</h2>
    <div class="chart-card"><form method="post" action="{action}">
      <div class="row g-3 mb-3">
        <div class="col-md-12"><label class="form-label">Activity *</label>
          <select required class="form-select" name="activity_id"><option value="">-- choose --</option>{ao}</select></div>
        <div class="col-md-12"><label class="form-label">Assignment Remarks</label>
          <textarea class="form-control" name="remarks" rows="2">{escape(s.get('remarks',''))}</textarea></div>
      </div>
      <hr>
      <div class="d-flex justify-content-between align-items-center mb-2">
        <h5 class="mb-0"><i class="bi bi-people-fill"></i> Allocations <small class="text-muted">(End date auto-calc: skips weekends + active blockers)</small></h5>
        <button type="button" class="btn btn-success btn-sm" onclick="addAlloc()"><i class="bi bi-plus-circle"></i> Add Person</button>
      </div>
      <div id="alloc-container">{ar}</div>
      {tpl}
      <div class="mt-4"><button class="btn btn-primary">Save</button> <a class="btn btn-outline-secondary" href="{url_for('assignments')}">Cancel</a></div>
    </form></div>
    <script>
      function addAlloc() {{
        const tpl = document.getElementById('alloc-template');
        document.getElementById('alloc-container').appendChild(tpl.content.cloneNode(true));
      }}
      function removeAlloc(btn) {{
        const rows = document.querySelectorAll('#alloc-container [data-alloc]');
        if (rows.length <= 1) {{ alert('At least one allocation is required.'); return; }}
        btn.closest('[data-alloc]').remove();
      }}
    </script>"""

def _pa(form, bls):
    rids = form.getlist("resource_id"); mds = form.getlist("mandays"); sds = form.getlist("start_date")
    out = []
    for rid, md, sd in zip(rids, mds, sds):
        if not rid or not md or not sd: continue
        try:
            md_f = float(md); md_v = int(md_f) if md_f == int(md_f) else md_f
            sd_d = datetime.fromisoformat(sd).date()
        except Exception: continue
        ed_d = add_working_days(sd_d, md_v, bls)
        out.append({"resource_id":rid,"mandays":md_v,"start_date":sd_d.isoformat(),"end_date":ed_d.isoformat()})
    return out

@app.route("/assignments/new", methods=["GET","POST"])
def assignment_new():
    data = load_data()
    if request.method == "POST":
        allocs = _pa(request.form, data.get("blockers",[]))
        if not allocs:
            flash("Please add at least one valid allocation.","danger")
            return render(assignment_form(data), "assignments")
        data["assignments"].append({"id": str(uuid.uuid4()),"activity_id": request.form["activity_id"],
            "remarks": request.form.get("remarks","").strip(),"allocations": allocs})
        save_data(data); flash(f"Assignment added with {len(allocs)} allocation(s).","success")
        return redirect(url_for("assignments"))
    return render(assignment_form(data), "assignments")

@app.route("/assignments/<sid>/edit", methods=["GET","POST"])
def assignment_edit(sid):
    data = load_data(); s = find(data["assignments"], sid)
    if not s: flash("Not found.","danger"); return redirect(url_for("assignments"))
    if request.method == "POST":
        allocs = _pa(request.form, data.get("blockers",[]))
        if not allocs:
            flash("Please add at least one valid allocation.","danger")
            return render(assignment_form(data, s), "assignments")
        s.update({"activity_id": request.form["activity_id"],"remarks": request.form.get("remarks","").strip(),"allocations": allocs})
        save_data(data); flash("Assignment updated.","success")
        return redirect(url_for("assignments"))
    return render(assignment_form(data, s), "assignments")

@app.route("/assignments/<sid>/delete", methods=["POST"])
def assignment_delete(sid):
    data = load_data()
    data["assignments"] = [x for x in data["assignments"] if x["id"]!=sid]
    save_data(data); flash("Assignment deleted.","warning")
    return redirect(url_for("assignments"))

# ===== BLOCKERS =====
@app.route("/blockers")
def blockers():
    data = load_data(); rows = ""
    for b in data.get("blockers", []):
        sd = datetime.fromisoformat(b["start_date"]).date()
        ed = datetime.fromisoformat(b["end_date"]).date()
        days = (ed - sd).days + 1
        rows += f"""<tr>
          <td><strong>{escape(b['name'])}</strong></td>
          <td>{b['start_date']}</td><td>{b['end_date']}</td>
          <td class="text-center" data-sort="{days}"><span class="blocker-badge">{days} day(s)</span></td>
          <td>{escape(b.get('remarks',''))}</td>
          <td class="text-end">
            <a class="btn btn-sm btn-outline-primary" href="{url_for('blocker_edit',bid=b['id'])}"><i class="bi bi-pencil"></i></a>
            <form method="post" action="{url_for('blocker_delete',bid=b['id'])}" class="d-inline" onsubmit="return confirm('Delete? End dates will recalc.')">
              <button class="btn btn-sm btn-outline-danger"><i class="bi bi-trash"></i></button>
            </form>
          </td></tr>"""
    body = f"""
    <div class="d-flex justify-content-between align-items-center mb-3">
      <h2 class="page-title">Blockers</h2>
      <div>
        <form method="post" action="{url_for('blocker_recalculate')}" class="d-inline">
          <button class="btn btn-outline-warning"><i class="bi bi-arrow-clockwise"></i> Recalculate End Dates</button>
        </form>
        <a class="btn btn-primary" href="{url_for('blocker_new')}"><i class="bi bi-plus-lg"></i> New Blocker</a>
      </div>
    </div>
    <div class="alert alert-info small"><i class="bi bi-info-circle"></i> Blockers are date ranges excluded from working days. Task end dates auto-recalculate on save.</div>
    <div class="chart-card">
      <table class="sortable-table table table-hover align-middle">
        <thead><tr><th>Name</th><th>Start</th><th>End</th><th class="text-center">Duration</th><th>Remarks</th><th data-sortable="false"></th></tr></thead>
        <tbody>{rows or '<tr><td colspan=6 class=text-center>No blockers yet.</td></tr>'}</tbody>
      </table>
    </div>"""
    return render(body, "blockers")

def blocker_form(b=None):
    b = b or {"name":"","start_date":date.today().isoformat(),"end_date":date.today().isoformat(),"remarks":""}
    title = "Edit Blocker" if b.get("id") else "New Blocker"
    action = url_for('blocker_edit', bid=b['id']) if b.get('id') else url_for('blocker_new')
    return f"""
    <h2 class="page-title">{title}</h2>
    <div class="chart-card"><form method="post" action="{action}">
      <div class="row g-3">
        <div class="col-md-12"><label class="form-label">Name *</label>
          <input required class="form-control" name="name" value="{escape(b['name'])}" placeholder="e.g. Hari Raya Public Holiday"></div>
        <div class="col-md-6"><label class="form-label">Start Date *</label>
          <input required type="date" class="form-control" name="start_date" value="{b['start_date']}"></div>
        <div class="col-md-6"><label class="form-label">End Date *</label>
          <input required type="date" class="form-control" name="end_date" value="{b['end_date']}"></div>
        <div class="col-md-12"><label class="form-label">Remarks</label>
          <textarea class="form-control" name="remarks" rows="3">{escape(b['remarks'])}</textarea></div>
      </div>
      <div class="mt-3"><button class="btn btn-primary">Save & Recalculate</button> <a class="btn btn-outline-secondary" href="{url_for('blockers')}">Cancel</a></div>
    </form></div>"""

@app.route("/blockers/new", methods=["GET","POST"])
def blocker_new():
    if request.method == "POST":
        data = load_data()
        data.setdefault("blockers", []).append({"id": str(uuid.uuid4()),
            "name": request.form["name"].strip(),"start_date": request.form["start_date"],
            "end_date": request.form["end_date"],"remarks": request.form.get("remarks","").strip()})
        recalculate_all_end_dates(data); save_data(data)
        flash("Blocker added. End dates recalculated.","success")
        return redirect(url_for("blockers"))
    return render(blocker_form(), "blockers")

@app.route("/blockers/<bid>/edit", methods=["GET","POST"])
def blocker_edit(bid):
    data = load_data(); b = find(data.get("blockers",[]), bid)
    if not b: flash("Not found.","danger"); return redirect(url_for("blockers"))
    if request.method == "POST":
        b.update({"name": request.form["name"].strip(),"start_date": request.form["start_date"],
            "end_date": request.form["end_date"],"remarks": request.form.get("remarks","").strip()})
        recalculate_all_end_dates(data); save_data(data)
        flash("Blocker updated. End dates recalculated.","success")
        return redirect(url_for("blockers"))
    return render(blocker_form(b), "blockers")

@app.route("/blockers/<bid>/delete", methods=["POST"])
def blocker_delete(bid):
    data = load_data()
    data["blockers"] = [b for b in data.get("blockers",[]) if b["id"]!=bid]
    recalculate_all_end_dates(data); save_data(data)
    flash("Blocker deleted. End dates recalculated.","warning")
    return redirect(url_for("blockers"))

@app.route("/blockers/recalculate", methods=["POST"])
def blocker_recalculate():
    data = load_data()
    recalculate_all_end_dates(data); save_data(data)
    flash("All task end dates recalculated.","info")
    return redirect(url_for("blockers"))

# ===== SETTINGS PAGE =====
@app.route("/settings")
def settings_page():
    data = load_data()
    sc = data["settings"]["scopes"]; st = data["settings"]["statuses"]
    pr = data["settings"]["priorities"]; pcm = get_person_colors_map(data)
    scope_rows = ""
    for i, x in enumerate(sc):
        scope_rows += f"""
        <div class="row g-2 align-items-center mb-2 py-2" style="border-left:4px solid {x['color']};padding-left:10px;background:#f9fafb;border-radius:6px">
          <div class="col-md-6"><input class="form-control form-control-sm" name="scope_name" value="{escape(x['name'])}" required></div>
          <div class="col-md-3"><input type="color" class="form-control form-control-color form-control-sm" name="scope_color" value="{x['color']}"></div>
          <div class="col-md-3 text-end">
            <span class="badge me-2" style="background-color:{x['color']};color:#fff">Preview</span>
            <form method="post" action="{url_for('settings_scope_delete', idx=i)}" class="d-inline" onsubmit="return confirm('Delete?')">
              <button class="btn btn-sm btn-outline-danger" type="submit"><i class="bi bi-trash"></i></button>
            </form>
          </div>
        </div>"""
    status_rows = ""
    for i, s in enumerate(st):
        status_rows += f"""
        <div class="row g-2 align-items-center mb-2">
          <div class="col-md-9"><input class="form-control form-control-sm" name="status_name" value="{escape(s)}" required></div>
          <div class="col-md-3 text-end">
            <form method="post" action="{url_for('settings_status_delete', idx=i)}" class="d-inline" onsubmit="return confirm('Delete?')">
              <button class="btn btn-sm btn-outline-danger" type="submit"><i class="bi bi-trash"></i></button>
            </form>
          </div>
        </div>"""
    priority_rows = ""
    for i, p in enumerate(pr):
        priority_rows += f"""
        <div class="row g-2 align-items-center mb-2">
          <div class="col-md-9"><input class="form-control form-control-sm" name="priority_name" value="{escape(p)}" required></div>
          <div class="col-md-3 text-end">
            <form method="post" action="{url_for('settings_priority_delete', idx=i)}" class="d-inline" onsubmit="return confirm('Delete?')">
              <button class="btn btn-sm btn-outline-danger" type="submit"><i class="bi bi-trash"></i></button>
            </form>
          </div>
        </div>"""
    people_rows = ""
    for r in data["resources"]:
        c = pcm.get(r["id"], "#888")
        people_rows += f"""
        <div class="row g-2 align-items-center mb-2 py-2" style="background:#f9fafb;border-radius:6px;padding:10px">
          <div class="col-md-6">
            <input type="hidden" name="resource_id" value="{r['id']}">
            <strong>{escape(r['name'])}</strong>
            <small class="text-muted ms-2">{escape(r.get('location',''))}</small>
          </div>
          <div class="col-md-3"><input type="color" class="form-control form-control-color form-control-sm" name="color" value="{c}"></div>
          <div class="col-md-3"><span class="badge" style="background-color:{c};color:#fff">{escape(r['name'])}</span></div>
        </div>"""
    body = f"""
    <h2 class="page-title"><i class="bi bi-gear"></i> Settings</h2>
    <div class="chart-card">
      <ul class="nav nav-tabs mb-3" role="tablist">
        <li class="nav-item"><button class="nav-link active" data-bs-toggle="tab" data-bs-target="#tab-scopes" type="button">Scopes</button></li>
        <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-statuses" type="button">Statuses</button></li>
        <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-priorities" type="button">Priorities</button></li>
        <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-people" type="button">People Colors</button></li>
        <li class="nav-item"><button class="nav-link" data-bs-toggle="tab" data-bs-target="#tab-backup" type="button">Backup & Export</button></li>
      </ul>
      <div class="tab-content">
        <div class="tab-pane fade show active" id="tab-scopes">
          <p class="text-muted small">Configure WBS scopes and their colors.</p>
          <form method="post" action="{url_for('settings_scopes_save')}">
            {scope_rows}<hr>
            <div class="row g-2 align-items-center">
              <div class="col-md-6"><input class="form-control form-control-sm" name="new_scope_name" placeholder="New scope name"></div>
              <div class="col-md-3"><input type="color" class="form-control form-control-color form-control-sm" name="new_scope_color" value="#6366f1"></div>
              <div class="col-md-3"><button class="btn btn-success btn-sm w-100" type="submit"><i class="bi bi-plus-circle"></i> Save</button></div>
            </div>
          </form>
        </div>
        <div class="tab-pane fade" id="tab-statuses">
          <form method="post" action="{url_for('settings_statuses_save')}">
            {status_rows}<hr>
            <div class="row g-2 align-items-center">
              <div class="col-md-9"><input class="form-control form-control-sm" name="new_status" placeholder="New status"></div>
              <div class="col-md-3"><button class="btn btn-success btn-sm w-100" type="submit"><i class="bi bi-plus-circle"></i> Save</button></div>
            </div>
          </form>
        </div>
        <div class="tab-pane fade" id="tab-priorities">
          <form method="post" action="{url_for('settings_priorities_save')}">
            {priority_rows}<hr>
            <div class="row g-2 align-items-center">
              <div class="col-md-9"><input class="form-control form-control-sm" name="new_priority" placeholder="New priority"></div>
              <div class="col-md-3"><button class="btn btn-success btn-sm w-100" type="submit"><i class="bi bi-plus-circle"></i> Save</button></div>
            </div>
          </form>
        </div>
        <div class="tab-pane fade" id="tab-people">
          <form method="post" action="{url_for('settings_people_save')}">
            {people_rows}
            <div class="mt-3"><button class="btn btn-primary btn-sm" type="submit"><i class="bi bi-save"></i> Save All</button></div>
          </form>
        </div>
        <div class="tab-pane fade" id="tab-backup">
          <div class="row g-3">
            <div class="col-md-4"><div class="card p-3 text-center h-100">
              <i class="bi bi-file-earmark-spreadsheet text-success" style="font-size:36px"></i>
              <h6 class="mt-2">Export to Excel</h6>
              <p class="small text-muted">Workplan in standard WBS/Task/Plan/Actual format</p>
              <a class="btn btn-success btn-sm" href="{url_for('settings_export_excel')}"><i class="bi bi-download"></i> Download .xlsx</a>
            </div></div>
            <div class="col-md-4"><div class="card p-3 text-center h-100">
              <i class="bi bi-file-earmark-code text-primary" style="font-size:36px"></i>
              <h6 class="mt-2">Export JSON</h6>
              <p class="small text-muted">Full project data backup</p>
              <a class="btn btn-primary btn-sm" href="{url_for('settings_export_json')}"><i class="bi bi-download"></i> Download .json</a>
            </div></div>
            <div class="col-md-4"><div class="card p-3 text-center h-100">
              <i class="bi bi-file-earmark-arrow-up text-warning" style="font-size:36px"></i>
              <h6 class="mt-2">Import JSON</h6>
              <p class="small text-muted">Replaces CURRENT project data.</p>
              <form method="post" action="{url_for('settings_import_json')}" enctype="multipart/form-data" onsubmit="return confirm('Replace current project data?')">
                <input type="file" name="file" accept=".json" class="form-control form-control-sm mb-2" required>
                <button class="btn btn-warning btn-sm" type="submit"><i class="bi bi-upload"></i> Upload</button>
              </form>
            </div></div>
          </div>
        </div>
      </div>
    </div>"""
    return render(body, "settings")

@app.route("/settings/scopes", methods=["POST"])
def settings_scopes_save():
    data = load_data()
    names = request.form.getlist("scope_name"); colors = request.form.getlist("scope_color")
    new_scopes = []; seen = set()
    for n, c in zip(names, colors):
        n = n.strip()
        if not n or n in seen: continue
        seen.add(n); new_scopes.append({"name": n, "color": c or "#6b7280"})
    nn = request.form.get("new_scope_name","").strip()
    if nn and nn not in seen:
        new_scopes.append({"name": nn, "color": request.form.get("new_scope_color","#6366f1")})
    data["settings"]["scopes"] = new_scopes
    save_data(data); flash("Scopes saved.","success")
    return redirect(url_for("settings_page"))

@app.route("/settings/scopes/delete/<int:idx>", methods=["POST"])
def settings_scope_delete(idx):
    data = load_data(); sc = data["settings"]["scopes"]
    if 0 <= idx < len(sc):
        sn = sc[idx]["name"]; in_use = sum(1 for a in data["activities"] if a["scope"]==sn)
        if in_use:
            flash(f"Cannot delete '{sn}' - {in_use} activities use it.","danger")
        else:
            sc.pop(idx); save_data(data); flash(f"Scope '{sn}' deleted.","warning")
    return redirect(url_for("settings_page"))

@app.route("/settings/statuses", methods=["POST"])
def settings_statuses_save():
    data = load_data()
    names = [n.strip() for n in request.form.getlist("status_name") if n.strip()]
    nn = request.form.get("new_status","").strip()
    if nn and nn not in names: names.append(nn)
    data["settings"]["statuses"] = names
    save_data(data); flash("Statuses saved.","success")
    return redirect(url_for("settings_page"))

@app.route("/settings/statuses/delete/<int:idx>", methods=["POST"])
def settings_status_delete(idx):
    data = load_data(); sts = data["settings"]["statuses"]
    if 0 <= idx < len(sts):
        s = sts[idx]; in_use = sum(1 for a in data["activities"] if a["status"]==s)
        if in_use: flash(f"Cannot delete '{s}' - {in_use} activities use it.","danger")
        else: sts.pop(idx); save_data(data); flash(f"Status '{s}' deleted.","warning")
    return redirect(url_for("settings_page"))

@app.route("/settings/priorities", methods=["POST"])
def settings_priorities_save():
    data = load_data()
    names = [n.strip() for n in request.form.getlist("priority_name") if n.strip()]
    nn = request.form.get("new_priority","").strip()
    if nn and nn not in names: names.append(nn)
    data["settings"]["priorities"] = names
    save_data(data); flash("Priorities saved.","success")
    return redirect(url_for("settings_page"))

@app.route("/settings/priorities/delete/<int:idx>", methods=["POST"])
def settings_priority_delete(idx):
    data = load_data(); ps = data["settings"]["priorities"]
    if 0 <= idx < len(ps):
        p = ps[idx]; in_use = sum(1 for a in data["activities"] if a["priority"]==p)
        if in_use: flash(f"Cannot delete '{p}' - {in_use} activities use it.","danger")
        else: ps.pop(idx); save_data(data); flash(f"Priority '{p}' deleted.","warning")
    return redirect(url_for("settings_page"))

@app.route("/settings/people", methods=["POST"])
def settings_people_save():
    data = load_data()
    rids = request.form.getlist("resource_id"); colors = request.form.getlist("color")
    new_pc = []
    for rid, c in zip(rids, colors):
        if rid: new_pc.append({"resource_id":rid,"color":c})
    data["settings"]["person_colors"] = new_pc
    save_data(data); flash("People colors saved.","success")
    return redirect(url_for("settings_page"))

@app.route("/settings/export-json")
def settings_export_json():
    slug = get_current_slug() or "project"
    return send_file(get_data_file(), as_attachment=True, download_name=f"{slug}.json")

@app.route("/settings/import-json", methods=["POST"])
def settings_import_json():
    f = request.files.get("file")
    if not f:
        flash("No file uploaded.","danger"); return redirect(url_for("settings_page"))
    try:
        new_data = json.load(f.stream)
        if not isinstance(new_data, dict) or "resources" not in new_data:
            raise ValueError("Invalid JSON structure.")
        # Preserve project_name from current if not in upload
        if "project_name" not in new_data:
            new_data["project_name"] = get_current_project_name()
        save_data(new_data)
        flash("Data imported into current project.","success")
    except Exception as e:
        flash(f"Import failed: {e}","danger")
    return redirect(url_for("settings_page"))

@app.route("/settings/export-excel")
def settings_export_excel():
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    except ImportError:
        flash("openpyxl not installed.","danger")
        return redirect(url_for("settings_page"))
    data = load_data()
    so = get_scopes(data); rm = {r["id"]:r for r in data["resources"]}
    rows = []
    for a in data["activities"]:
        asgn = next((s for s in data["assignments"] if s["activity_id"]==a["id"]), None)
        if asgn and asgn.get("allocations"):
            res_str = ", ".join(rm.get(al["resource_id"],{}).get("name","?") for al in asgn["allocations"])
            budget = sum(al["mandays"] for al in asgn["allocations"])
            starts = [datetime.fromisoformat(al["start_date"]).date() for al in asgn["allocations"]]
            ends = [datetime.fromisoformat(al["end_date"]).date() for al in asgn["allocations"]]
            ps = min(starts); pe = max(ends)
        else:
            res_str = ""; budget = 0; ps = None; pe = None
        rows.append({"scope":a["scope"],"name":a["name"],"resource":res_str,"budget":budget,
            "plan_start":ps,"plan_end":pe,"pct_complete":a["pct_complete"],"status":a["status"]})
    si = {s:i for i,s in enumerate(so)}
    rows.sort(key=lambda r:(si.get(r["scope"], 99), r["plan_start"] or datetime(9999,1,1).date()))
    wb = Workbook(); ws = wb.active; ws.title = "Work Plan"
    thin = Side(border_style="thin", color="999999")
    border = Border(top=thin, left=thin, right=thin, bottom=thin)
    yellow = PatternFill("solid", fgColor="FFFF00")
    hf = Font(bold=True); center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws["B2"]="WBS"; ws["C2"]="Task Name"; ws["D2"]="Resource"; ws["E2"]="Budget"
    ws["F2"]="Plan"; ws.merge_cells("F2:G2"); ws["H2"]="Actual"; ws.merge_cells("H2:I2")
    ws["J2"]="Actuals"; ws["K2"]="ETC"; ws["L2"]="EAC"; ws["M2"]="Variance"; ws["N2"]="Variance"
    ws["E3"]="MD"; ws["F3"]="Start"; ws["G3"]="End"; ws["H3"]="Start"; ws["I3"]="End"
    ws["J3"]="MD"; ws["K3"]="MD"; ws["L3"]="MD"; ws["M3"]="EAC"; ws["N3"]="Timeline"
    for col in "BCDEFGHIJKLMN":
        for row in (2,3):
            c = ws[f"{col}{row}"]; c.fill = yellow; c.font = hf; c.alignment = center; c.border = border
    cr = 4; last_scope = None
    for r in rows:
        ws.cell(row=cr, column=2, value=r["scope"] if r["scope"] != last_scope else "")
        ws.cell(row=cr, column=3, value=r["name"])
        ws.cell(row=cr, column=4, value=r["resource"])
        ws.cell(row=cr, column=5, value=r["budget"])
        ws.cell(row=cr, column=6, value=r["plan_start"].strftime("%d-%b") if r["plan_start"] else "")
        ws.cell(row=cr, column=7, value=r["plan_end"].strftime("%d-%b") if r["plan_end"] else "")
        if r["status"] == "Done":
            ws.cell(row=cr, column=8, value=r["plan_start"].strftime("%d-%b") if r["plan_start"] else "")
            ws.cell(row=cr, column=9, value=r["plan_end"].strftime("%d-%b") if r["plan_end"] else "")
            ws.cell(row=cr, column=10, value=r["budget"])
        last_scope = r["scope"]
        for ci in range(2, 15):
            cell = ws.cell(row=cr, column=ci); cell.border = border
            if ci >= 5: cell.alignment = Alignment(horizontal="center")
        cr += 1
    widths = {"A":2,"B":22,"C":36,"D":28,"E":10,"F":12,"G":12,"H":12,"I":12,"J":10,"K":10,"L":10,"M":12,"N":12}
    for col, w in widths.items(): ws.column_dimensions[col].width = w
    ws.row_dimensions[1].height = 8
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    slug = get_current_slug() or "workplan"
    fname = f"{slug}_workplan_{date.today().isoformat()}.xlsx"
    return send_file(buf, as_attachment=True, download_name=fname, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ===== DASHBOARD =====
@app.route("/")
def dashboard():
    data = load_data()
    flat = flatten_allocations(data)
    fc = compute_forecast(data, flat)
    total_md = fc["total_md"]
    completed_md = sum(x["mandays"]*x["pct_complete"]/100 for x in flat)
    pct = (completed_md/total_md*100) if total_md else 0
    act_count = len({x["activity_id"] for x in flat})
    scope_opts = "".join(f"<option value='{escape(s)}'>{escape(s)}</option>" for s in get_scopes(data))
    status_opts = "".join(f"<option value='{escape(s)}'>{escape(s)}</option>" for s in get_statuses(data))
    res_opts = "".join(f"<option value='{r['id']}'>{escape(r['name'])}</option>" for r in data['resources'])
    forecast_display = f"{fc['optimistic']} <small class='text-muted'>to</small> {fc['pessimistic']}" if fc['optimistic'] != '-' else "-"
    tooltip = f"Optimistic = first start ({fc['first_start']}) + ceil({fc['total_md']:.1f} MD &divide; {fc['num_resources']} people) = {fc['duration_md']} working days. Pessimistic = latest end date in plan."
    body = f"""
    <h2 class="page-title">Dashboard</h2>
    <div class="chart-card">
      <div class="row g-3">
        <div class="col-md-4"><label class="form-label fw-semibold">Filter by Scope</label>
          <select id="f-scope" class="form-select" multiple size="3">{scope_opts}</select></div>
        <div class="col-md-4"><label class="form-label fw-semibold">Filter by Status</label>
          <select id="f-status" class="form-select" multiple size="3">{status_opts}</select></div>
        <div class="col-md-4"><label class="form-label fw-semibold">Filter by Resource</label>
          <select id="f-resource" class="form-select" multiple size="3">{res_opts}</select></div>
        <div class="col-12">
          <button class="btn btn-primary btn-sm" onclick="loadCharts()"><i class="bi bi-funnel"></i> Apply</button>
          <button class="btn btn-outline-secondary btn-sm" onclick="clearFilters()">Clear</button>
        </div>
      </div>
    </div>
    <div class="row g-3 mb-3">
      <div class="col-md-3"><div class="card card-kpi p-3"><div class="label">Total Mandays</div><div class="value" id="kpi-md">{total_md:.1f}</div></div></div>
      <div class="col-md-3"><div class="card card-kpi p-3"><div class="label">% Complete</div><div class="value" id="kpi-pct">{pct:.1f}%</div></div></div>
      <div class="col-md-3"><div class="card card-kpi p-3"><div class="label">Activities</div><div class="value" id="kpi-act">{act_count}</div></div></div>
      <div class="col-md-3"><div class="card card-kpi p-3">
        <div class="label">Forecast Completion <i class="bi bi-info-circle text-muted" data-bs-toggle="tooltip" title="{tooltip}"></i></div>
        <div class="value" id="kpi-fc" style="font-size:14px;line-height:1.4">{forecast_display}</div>
      </div></div>
    </div>
    <div class="row g-3">
      <div class="col-md-12"><div class="chart-card"><div id="chart-gantt" style="height:420px"></div></div></div>
      <div class="col-md-7"><div class="chart-card"><div id="chart-heatmap" style="height:380px"></div></div></div>
      <div class="col-md-5"><div class="chart-card"><div id="chart-donut" style="height:380px"></div></div></div>
      <div class="col-md-12"><div class="chart-card"><div id="chart-burndown" style="height:340px"></div></div></div>
    </div>
    <script>
      // Init tooltips
      document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(el => new bootstrap.Tooltip(el));
      function getSelected(id){{return Array.from(document.getElementById(id).selectedOptions).map(o=>o.value);}}
      function clearFilters(){{['f-scope','f-status','f-resource'].forEach(id=>{{Array.from(document.getElementById(id).options).forEach(o=>o.selected=false);}}); loadCharts();}}
      async function loadCharts(){{
        const params = new URLSearchParams();
        getSelected('f-scope').forEach(v=>params.append('scope',v));
        getSelected('f-status').forEach(v=>params.append('status',v));
        getSelected('f-resource').forEach(v=>params.append('resource',v));
        const r = await fetch('/api/charts?'+params.toString());
        const d = await r.json();
        document.getElementById('kpi-md').textContent  = d.kpi.total_md.toFixed(1);
        document.getElementById('kpi-pct').textContent = d.kpi.pct.toFixed(1)+'%';
        document.getElementById('kpi-act').textContent = d.kpi.act_count;
        if (d.kpi.forecast && d.kpi.forecast.optimistic && d.kpi.forecast.optimistic !== '-') {{
          document.getElementById('kpi-fc').innerHTML = d.kpi.forecast.optimistic + " <small class='text-muted'>to</small> " + d.kpi.forecast.pessimistic;
        }} else {{
          document.getElementById('kpi-fc').textContent = '-';
        }}
        Plotly.newPlot('chart-gantt',    d.gantt.data,    d.gantt.layout,    {{responsive:true,displayModeBar:false}});
        Plotly.newPlot('chart-heatmap',  d.heatmap.data,  d.heatmap.layout,  {{responsive:true,displayModeBar:false}});
        Plotly.newPlot('chart-donut',    d.donut.data,    d.donut.layout,    {{responsive:true,displayModeBar:false}});
        Plotly.newPlot('chart-burndown', d.burndown.data, d.burndown.layout, {{responsive:true,displayModeBar:false}});
      }}
      loadCharts();
    </script>"""
    return render(body, "dashboard")

@app.route("/api/charts")
def api_charts():
    data = load_data()
    flat = flatten_allocations(data)
    sc_colors = get_scope_colors(data)
    f_scope = request.args.getlist("scope"); f_status = request.args.getlist("status"); f_resource = request.args.getlist("resource")
    def keep(x):
        if f_scope and x["scope"] not in f_scope: return False
        if f_status and x["status"] not in f_status: return False
        if f_resource and x["resource_id"] not in f_resource: return False
        return True
    items = [x for x in flat if keep(x)]
    fc = compute_forecast(data, items)
    total_md = fc["total_md"]
    completed_md = sum(x["mandays"]*x["pct_complete"]/100 for x in items)
    pct = (completed_md/total_md*100) if total_md else 0
    act_count = len({x["activity_id"] for x in items})
    gt = {}
    for x in items:
        s = x["scope"]; c = sc_colors.get(s, "#888")
        gt.setdefault(s, {"x":[],"y":[],"base":[],"text":[],"name":s,"type":"bar","orientation":"h","marker":{"color":c}})
        sd = datetime.fromisoformat(x["start_date"]).date(); ed = datetime.fromisoformat(x["end_date"]).date()
        dms = ((ed-sd).days+1)*86400000
        gt[s]["base"].append(sd.isoformat()); gt[s]["x"].append(dms)
        gt[s]["y"].append(f"{x['activity_name']}<br>{x['resource_name']}"); gt[s]["text"].append(f"{x['mandays']} md")
    gantt = {"data": list(gt.values()),"layout":{"title":"Project Timeline","barmode":"stack","xaxis":{"type":"date"},"yaxis":{"automargin":True},"margin":{"l":260,"r":20,"t":50,"b":40}}}
    weeks = {}
    for x in items:
        sd = datetime.fromisoformat(x["start_date"]).date(); wk = sd - timedelta(days=sd.weekday()); k = wk.isoformat()
        weeks.setdefault(k, {}); weeks[k][x["resource_name"]] = weeks[k].get(x["resource_name"], 0) + x["mandays"]
    wks = sorted(weeks.keys()); rnames = sorted({x["resource_name"] for x in items})
    z = [[weeks[w].get(r, 0) for w in wks] for r in rnames]
    heatmap = {"data":[{"type":"heatmap","z":z,"x":wks,"y":rnames,"colorscale":"Blues","showscale":True,"hovertemplate":"%{y}<br>Week of %{x}<br>%{z} mandays<extra></extra>"}],
               "layout":{"title":"Resource Productivity","xaxis":{"title":"Week starting"},"yaxis":{"automargin":True},"margin":{"l":160,"r":20,"t":50,"b":60}}}
    st_t = {}
    for x in items: st_t[x["scope"]] = st_t.get(x["scope"], 0) + x["mandays"]
    donut = {"data":[{"type":"pie","hole":0.55,"labels":list(st_t.keys()),"values":list(st_t.values()),"marker":{"colors":[sc_colors.get(s,"#888") for s in st_t.keys()]}}],
             "layout":{"title":"Effort by Scope","margin":{"l":20,"r":20,"t":50,"b":20}}}
    burn_x, burn_y = [], []
    if items:
        start = min(datetime.fromisoformat(x["start_date"]).date() for x in items)
        end = max(datetime.fromisoformat(x["end_date"]).date() for x in items)
        total = sum(x["mandays"] for x in items); d = start
        while d <= end:
            burned = 0
            for x in items:
                sd = datetime.fromisoformat(x["start_date"]).date(); ed = datetime.fromisoformat(x["end_date"]).date()
                if d >= ed: burned += x["mandays"]*x["pct_complete"]/100
                elif d >= sd:
                    span = (ed-sd).days+1; pd_ = (d-sd).days+1
                    burned += x["mandays"]*x["pct_complete"]/100*(pd_/span)
            burn_x.append(d.isoformat()); burn_y.append(round(total-burned, 2))
            d += timedelta(days=1)
    burndown = {"data":[
        {"type":"scatter","mode":"lines","x":burn_x,"y":burn_y,"name":"Remaining","line":{"color":"#ef4444","width":3}},
        {"type":"scatter","mode":"lines","x":[burn_x[0],burn_x[-1]] if burn_x else [],"y":[total,0] if burn_x else [],"name":"Ideal","line":{"color":"#94a3b8","dash":"dash"}}
    ],"layout":{"title":"Burn-down","xaxis":{"title":"Date"},"yaxis":{"title":"Mandays remaining"},"margin":{"l":60,"r":20,"t":50,"b":50}}}
    return jsonify({"kpi":{"total_md":total_md,"pct":pct,"act_count":act_count,"forecast":{"optimistic":fc["optimistic"],"pessimistic":fc["pessimistic"]}},
                    "gantt":gantt,"heatmap":heatmap,"donut":donut,"burndown":burndown})

# ===== TIMELINE =====
@app.route("/timeline")
def timeline():
    body = """
    <div class="d-flex justify-content-between align-items-center mb-3">
      <h2 class="page-title">Timeline</h2>
      <div class="text-muted small"><i class="bi bi-info-circle"></i>
        Top: activity Gantt segmented by person %. Bottom: daily workload. Red bands = blockers.
      </div>
    </div>
    <div class="chart-card"><div id="chart-timeline" style="height:850px"></div></div>
    <script>
      async function loadTimeline() {
        const r = await fetch('/api/timeline');
        const d = await r.json();
        Plotly.newPlot('chart-timeline', d.data, d.layout, {responsive:true, displayModeBar:true});
      }
      loadTimeline();
    </script>"""
    return render(body, "timeline")

@app.route("/api/timeline")
def api_timeline():
    data = load_data()
    rm = {r["id"]: r for r in data["resources"]}; am = {a["id"]: a for a in data["activities"]}
    sp = sorted(rm.values(), key=lambda r: r["name"])
    pcm = get_person_colors_map(data)
    pc = {p["name"]: pcm.get(p["id"], DEFAULT_PALETTE[i % len(DEFAULT_PALETTE)]) for i, p in enumerate(sp)}
    def es(s):
        if not s.get("allocations"): return "9999"
        return min(al["start_date"] for al in s["allocations"])
    sa = sorted(data["assignments"], key=es)
    gtp = {}; yl = []
    for s in sa:
        act = am.get(s["activity_id"])
        if not act or not s.get("allocations"): continue
        lab = act["name"]; yl.append(lab)
        starts = [datetime.fromisoformat(al["start_date"]).date() for al in s["allocations"]]
        ends = [datetime.fromisoformat(al["end_date"]).date() for al in s["allocations"]]
        bs = min(starts); be = max(ends); tms = ((be - bs).days + 1) * 86400000
        tmd = sum(al["mandays"] for al in s["allocations"])
        if tmd == 0: continue
        cms = 0
        for al in s["allocations"]:
            r = rm.get(al["resource_id"])
            if not r: continue
            pn = r["name"]; share = al["mandays"] / tmd; seg_ms = tms * share
            ssd = bs + timedelta(milliseconds=cms); sed = bs + timedelta(milliseconds=cms + seg_ms)
            t = gtp.setdefault(pn, {"type":"bar","orientation":"h","name":pn,"marker":{"color":pc.get(pn,"#888")},
                "legendgroup":pn,"x":[],"y":[],"base":[],"customdata":[],
                "hovertemplate":"<b>%{y}</b><br>" + pn + ": %{customdata[0]} md (%{customdata[1]:.0f}%)<br>%{base} -> %{customdata[2]}<extra></extra>",
                "xaxis":"x","yaxis":"y","showlegend": True})
            t["x"].append(seg_ms); t["y"].append(lab); t["base"].append(ssd.isoformat())
            t["customdata"].append([al["mandays"], share*100, sed.isoformat()])
            cms += seg_ms
    bls = data.get("blockers", []); daily = {}; ad = set()
    for s in data["assignments"]:
        for al in s.get("allocations", []):
            r = rm.get(al["resource_id"])
            if not r: continue
            pn = r["name"]; sd = datetime.fromisoformat(al["start_date"]).date(); ed = datetime.fromisoformat(al["end_date"]).date()
            wd = working_days_between(sd, ed, bls)
            if not wd: continue
            pd_ = al["mandays"] / len(wd)
            for d in wd:
                k = d.isoformat(); ad.add(k); daily.setdefault(k, {})
                daily[k][pn] = daily[k].get(pn, 0) + pd_
    sd_list = sorted(ad); wt = []
    for pn in [p["name"] for p in sp]:
        ys = [round(daily.get(d, {}).get(pn, 0), 2) for d in sd_list]
        wt.append({"type":"bar","name":pn,"x": sd_list, "y": ys,"marker":{"color":pc.get(pn,"#888")},
            "legendgroup":pn, "showlegend":False,"hovertemplate": pn + ": <b>%{y} md</b><extra></extra>",
            "xaxis":"x2","yaxis":"y2"})
    at = list(gtp.values()) + wt
    shapes = []; ax = []
    for b in bls:
        sd = b["start_date"]; ed_d = datetime.fromisoformat(b["end_date"]).date() + timedelta(days=1)
        shapes.append({"type":"rect","xref":"x","yref":"paper","x0":sd,"x1":ed_d.isoformat(),"y0":0,"y1":1,
            "fillcolor":"rgba(239, 68, 68, 0.12)","line":{"width":0},"layer":"below"})
        ax.append({"xref":"x","yref":"paper","x":sd,"y":1.01,"showarrow":False,
            "text":f"<span style='color:#991b1b;font-size:10px'>&#9650; {escape(b['name'])}</span>","xanchor":"left"})
    layout = {"barmode":"stack","hovermode":"x unified","height":820,
        "margin":{"l":260,"r":40,"t":80,"b":80},
        "legend":{"orientation":"h","yanchor":"top","y":-0.12,"x":0,"xanchor":"left","title":{"text":"<b>People</b>"}},
        "xaxis":{"type":"date","domain":[0,1],"anchor":"y","showspikes":True,"spikemode":"across","spikethickness":1.5,"spikecolor":"#94a3b8","spikedash":"dot","spikesnap":"cursor","showgrid":True,"gridcolor":"#f1f5f9"},
        "yaxis":{"domain":[0.42,1],"automargin":True,"title":{"text":"<b>Activities</b>"},"categoryorder":"array","categoryarray":list(reversed(yl)),"showgrid":True,"gridcolor":"#f1f5f9"},
        "xaxis2":{"type":"date","domain":[0,1],"anchor":"y2","matches":"x","showspikes":True,"spikemode":"across","spikethickness":1.5,"spikecolor":"#94a3b8","spikedash":"dot","spikesnap":"cursor","showgrid":True,"gridcolor":"#f1f5f9","title":{"text":"<b>Date</b>"}},
        "yaxis2":{"domain":[0,0.35],"anchor":"x2","title":{"text":"<b>Mandays / day</b>"},"showgrid":True,"gridcolor":"#f1f5f9"},
        "plot_bgcolor":"#ffffff","paper_bgcolor":"#ffffff","shapes": shapes,
        "annotations":[
            {"xref":"paper","yref":"paper","x":0,"y":1.06,"showarrow":False,"text":"<b>Activity Gantt (segmented by person)</b>","font":{"size":13,"color":"#374151"},"xanchor":"left"},
            {"xref":"paper","yref":"paper","x":0,"y":0.38,"showarrow":False,"text":"<b>Daily Workload - Red bands = Blockers</b>","font":{"size":13,"color":"#374151"},"xanchor":"left"},
        ] + ax}
    return jsonify({"data": at, "layout": layout})

if __name__ == "__main__":
    ensure_projects_dir()
    load_data()
    print("\n  ProjectTracker v7 running at: http://127.0.0.1:5000\n")
    app.run(debug=True, host="127.0.0.1", port=5000)
