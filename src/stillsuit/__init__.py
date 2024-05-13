from dataclasses import dataclass
import sqlite3
import yaml
import os


@dataclass
class StillSuit:
    config: dict = None
    dbname: str = ":memory:"

    BASE_SCHEMA = {
      "filter": {
        "columns": [
          {"name":"__filter_id", "type":"INTEGER", "constraints": "PRIMARY KEY"}
        ],
        "relationships": [],
        "static": True
      },
      "data": {
        "columns": [
          {"name":"__data_id", "type":"INTEGER", "constraints": "PRIMARY KEY"}
        ],
        "relationships": [],
        "static": False
      },
      "trigger": {
        "columns": [
          {"name":"__trigger_id", "type":"INTEGER", "constraints": "PRIMARY KEY"},
          {"name":"__filter_id", "type":"INTEGER", "constraints": ""},
          {"name":"__data_id", "type":"INTEGER", "constraints": ""},
        ],
        "relationships": [{"filter":"__filter_id"}, {"data":"__data_id"}],
        "static": False
      },
      "simulation": {
        "columns": [
          {"name":"__simulation_id", "type":"INTEGER", "constraints": "PRIMARY KEY"}
        ],
        "relationships": [],
        "static": True
      },
      "event": {
        "columns": [
          {"name":"__event_id", "type":"INTEGER", "constraints": "PRIMARY KEY"},
          {"name":"__simulation_id", "type":"INTEGER", "constraints": ""},
        ],
        "relationships": [{"simulation":"__simulation_id"},],
        "static": False
      },
      "trigger_map": {
        "columns": [
          {"name":"__trigger_map_id", "type":"INTEGER", "constraints": "PRIMARY KEY"},
          {"name":"__event_id", "type":"INTEGER", "constraints": ""},
          {"name":"__trigger_id", "type":"INTEGER", "constraints": ""},
        ],
        "relationships": [{"event":"__event_id"}, {"trigger":"__trigger_id"}],
        "static": False
      },
    }

    STATIC_SCHEMA = {k:v for k, v in BASE_SCHEMA.items() if v['static']}
    

    def __post_init__(self):
        self.db, self.schema = self.connect(self.config, self.dbname)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.db.commit()

    def insert_static(self, d):
        # FIXME do any sort of sanity checking
        for t in d:
            sql = "INSERT INTO %s(%s) VALUES (%s);" % (t, ",".join(d[t]), ",".join(["?"] * len(d[t])))
            self.db.cursor().execute(sql, tuple(d[t].values()))
            

    def insert(self, d):
        assert not (set(self.BASE_SCHEMA) - set(d))
         

    @classmethod
    def db_schema(cls, db):
        return {n:s  for n, s in db.cursor().execute("SELECT name, sql FROM sqlite_master WHERE type='table';")}

    @classmethod
    def load_schema_from_config(cls, config):
        with open(config) as f:
            user_schema = yaml.safe_load(f)
        base_tables = cls.BASE_SCHEMA
        assert not (set(base_tables) - set(user_schema))
        for t in base_tables:
            user_schema[t]['columns'] += base_tables[t]['columns']
            user_schema[t].setdefault('relationships',[]).extend(base_tables[t]['relationships'])
            for c in user_schema[t]['columns']:
                if "constraints" not in c:
                    c["constraints"] = ""
        return user_schema

    @classmethod
    def connect(cls, config, dbname):
        def init_tables(__schema, __db):
            def column(c):
                return "%s %s %s" % (
                    c['name'], 
                    c['type'], 
                    c['constraints']
                )
         
            def foreign_keys(table, relationships):
                x = ["FOREIGN KEY (%s) REFERENCES %s(%s)" % (c,t,c) for d in relationships for t,c in d.items()]
                return x
            for t in __schema:
                fs = [column(c) for c in __schema[t]['columns']]
                fs += foreign_keys(t, __schema[t]['relationships'])
                q = "CREATE TABLE IF NOT EXISTS %s (%s)" % (t, ", ".join(fs))
                __db.cursor().execute(q)
        
            __db.commit()

        def new_db(_schema, _dbname = ":memory:"):
            _db = sqlite3.connect(_dbname)
            init_tables(_schema, _db)
            return _db, _schema

        schema = cls.load_schema_from_config(config)

        if os.path.exists(dbname):
            db_ref, _ = new_db(schema)
            db = sqlite3.connect(dbname)
            if cls.db_schema(db_ref) == cls.db_schema(db):
                 db_ref.close()
                 return db, schema
            else:
                 db_ref.close()
                 db.close()
                 raise ValueError("Database schema does not match")
        else:
            return new_db(schema, dbname)
