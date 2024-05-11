from dataclasses import dataclass
import sqlite3
import yaml
import os


@dataclass
class StillSuit:
    config: dict = None
    dbname: str = ":memory:"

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
    

    def __post_init__(self):
        self.db = self.connect(self.config, self.dbname)

    @classmethod
    def schema(cls, db):
        return {n:s  for n, s in db.cursor().execute("SELECT name, sql FROM sqlite_master WHERE type='table';")}

    @classmethod
    def load_schema_from_config(cls, config):
        with open(config) as f:
            user_schema = yaml.safe_load(f)
        base_tables = cls.BASE_SCHEMA['tables']
        # FIXME it would be pretty easy to support additional relationships in the YAML definition if we allow them to pass through here
        relationships = cls.BASE_SCHEMA['relationships']
        assert not set(base_tables) - set(user_schema)
        for t in base_tables:
            user_schema[t]['columns'] += base_tables[t]['columns']
            for c in user_schema[t]['columns']:
                if "constraints" not in c:
                    c["constraints"] = ""
        return user_schema, relationships

    @classmethod
    def connect(cls, config, dbname):
        def init_tables(schema, relationships, db):
            def column(c):
                return "%s %s %s" % (
                    c['name'], 
                    c['type'], 
                    c['constraints']
                )
         
            def foreign_keys(table, relationships):
                x = ["FOREIGN KEY (%s) REFERENCES %s(%s)" % (c,t,c) for d in relationships[table] for t,c in d.items()]
                return x
        
            for t in schema:
                fs = [column(c) for c in schema[t]['columns']]
                fs += foreign_keys(t, relationships)
                q = "CREATE TABLE IF NOT EXISTS %s (%s)" % (t, ", ".join(fs))
                db.cursor().execute(q)
        
            db.commit()

        def new_db(config, dbname = ":memory:"):
            schema, relationships = cls.load_schema_from_config(config)
            db = sqlite3.connect(dbname)
            init_tables(schema, relationships, db)
            return db
        if os.path.exists(dbname):
            db_ref = new_db(config)
            db = sqlite3.connect(dbname)
            ref_schema = cls.schema(db_ref)
            db_schema = cls.schema(db)
            db_ref.close()
            if ref_schema == db_schema:
                 return db
            else:
                 db.close()
                 raise ValueError("Database schema does not match")
        else:
            return new_db(config, dbname)

