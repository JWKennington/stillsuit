from dataclasses import dataclass
import sqlite3
import yaml
import os

BASE_SCHEMA = {
  "tables": {
    "filter": {"columns": [{"name":"__filter_id", "type":"INTEGER", "constraints": "PRIMARY KEY"}]},
    "data": {"columns": [{"name":"__data_id", "type":"INTEGER", "constraints": "PRIMARY KEY"}]},
    "trigger": {"columns": [
        {"name":"__trigger_id", "type":"INTEGER", "constraints": "PRIMARY KEY"},
        {"name":"__filter_id", "type":"INTEGER", "constraints": ""},
        {"name":"__data_id", "type":"INTEGER", "constraints": ""},
      ]
    },
    "simulation": {"columns": [{"name":"__simulation_id", "type":"INTEGER", "constraints": "PRIMARY KEY"}]},
    "event": {"columns": [
        {"name":"__event_id", "type":"INTEGER", "constraints": "PRIMARY KEY"},
        {"name":"__simulation_id", "type":"INTEGER", "constraints": ""},
      ]
    },
    "trigger_map": {"columns": [
        {"name":"__trigger_map_id", "type":"INTEGER", "constraints": "PRIMARY KEY"},
        {"name":"__event_id", "type":"INTEGER", "constraints": ""},
        {"name":"__trigger_id", "type":"INTEGER", "constraints": ""},
      ]
    },
  },
  "relationships": {
      "filter": [],
      "data": [],
      "trigger": [{"filter":"__filter_id"}, {"data":"__data_id"}],
      "simulation": [],
      "event": [{"simulation":"__simulation_id"},],
      "trigger_map": [{"event":"__event_id"}, {"trigger":"__trigger_id"}],
  }
}
    

#REQUIRED_TABLES = ("filter", "data", "trigger", "simulation", "event", "trigger_map")
#RESERVED_COLUMNS = {
#    "filter": ["__filter_id",],
#    "data": ["__data_id",],
#    "trigger": ["__trigger_id",],
#    "simulation": ["__simulation_id",],
#    "event": ["__event_id",],
#    "trigger_map": ["__trigger_map_id",],
#}
#
#REQUIRED_RELATIONSHIPS = {
#    "filter": [],
#    "data": [],
#    "trigger": [{"filter":"__filter_id"}, {"data":"__data_id"}],
#    "simulation": [],
#    "event": [{"simulation":"__simulation_id"},],
#    "trigger_map": [{"event":"__event_id"}, {"trigger":"__trigger_id"}],
#}

def foreign_keys(table, relationships):
    x = ["FOREIGN KEY (%s) REFERENCES %s(%s)" % (c,t,c) for d in relationships[table] for t,c in d.items()]
    return x

def load_schema(config):
    with open(config) as f:
        user_schema = yaml.safe_load(f)
    base_tables = BASE_SCHEMA['tables']
    # FIXME it would be pretty easy to support additional relationships in the YAML definition if we allow them to pass through here
    relationships = BASE_SCHEMA['relationships']
    assert not set(base_tables) - set(user_schema)
    for t in base_tables:
        user_schema[t]['columns'] += base_tables[t]['columns']
        for c in user_schema[t]['columns']:
            if "constraints" not in c:
                c["constraints"] = ""
    return user_schema, relationships

def column(c):
    return "%s %s %s" % (
        c['name'], 
        c['type'], 
        c['constraints']
    ) 

def init_tables(config, db):
    pass

def new_db(config, dbname = ":memory:"):
    schema, relationships = load_schema(config)
    db = sqlite3.connect(dbname)

#    foreign_key_map = {
#        "trigger": ["__filter_id INTEGER, FOREIGN KEY (__filter_id) REFERENCES filter(__filter_id)"],
#        "trigger": ["__data_id INTEGER, FOREIGN KEY (__data_id) REFERENCES data(__data_id)"],
#        "event": ["__simulation_id INTEGER, FOREIGN KEY (__simulation_id) REFERENCES simulation(__simulation_id)"],
#        "trigger_map": ["__event_id INTEGER, FOREIGN KEY (__event_id) REFERENCES event(__event_id)"],
#        "trigger_map": ["__trigger_id INTEGER, FOREIGN KEY (__trigger_id) REFERENCES event(__trigger_id)"]
#    }
    for t in schema:
        fs = [column(c) for c in schema[t]['columns']]
        #fs = ["__%s_id INTEGER PRIMARY KEY" % t]
        #fs += ["%s %s%s%s" % (c['name'], c['type'], "" if "default" not in c else " DEFAULT ", "" if "default" not in c else " %s " % c['default']) for c in schema[t]['columns']]
        fs += foreign_keys(t, relationships)#[] if t not in foreign_key_map else foreign_key_map[t]
        q = "CREATE TABLE IF NOT EXISTS %s (%s)" % (t, ", ".join(fs))
        print (q)
        db.cursor().execute(q)
    db.commit()
    return db

def schema(db):
    return {n:s  for n, s in db.cursor().execute("SELECT name, sql FROM sqlite_master WHERE type='table';")}

def connect(config, dbname):
    if os.path.exists(dbname):
        db_ref = new_db(config)
        db = sqlite3.connect(dbname)
        ref_schema = schema(db_ref)
        db_schema = schema(db)
        db_ref.close()
        if ref_schema == db_schema:
             return db
        else:
             db.close()
             raise ValueError("Database schema does not match")
    else:
        return new_db(config, dbname)

@dataclass
class StillSuit:
    config: dict = None
    dbname: str = ":memory:"

    def __post_init__(self):
        self.db = connect(self.config, self.dbname)
