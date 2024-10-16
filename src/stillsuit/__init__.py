from dataclasses import dataclass
import sqlite3
import yaml
import os
import numpy as np


@dataclass
class StillSuit:
    """
    This class provides an interface to an sqlite database that facilitates the
    storage of gravitational wave results.  It defines methods that are largely
    agnostic about e.g., column names, but some tables must exist and some
    relationships must exist.

       These tables will be related in the following way

        --------     ------------
       | filter |   | simulation |
        --------     ------------
            |              |         static tables (defined up front)
      ------------------------------------------------------------------------------------------------------
            |              |         dynamic tables (appended to as analysis progresses)
            v              v
        ---------       -------
       | trigger |     | event |
        ---------       -------
           ^      \\       |
           |       \\      V
        ------     ===============
       | data |   || trigger map || This table is automatically generated
        ------     ===============

    Users define their own column names in a yaml file called "config" that will be
    provided to this class to initialize it. It is required always since it also
    defines schema validation.

    When starting an analysis from scratch, it is expected that the user will
    first insert some static data in the filter table (e.g., a table defining CBC
    template parameters or burst template parameters) and a simulation table
    (optional) if injections were performed which holds parameters about a
    simulated signal put into the data.

    As an analysis progresses, it is expected that events are inserted one by
    one. Events are actually a relationship between three tables 1) a trigger table
    holding measured parameters of one GW detector search; 2) an event table which
    holds data corresponding to the gravitational wave event defined a the
    collection of one or more triggers and 3) a data table which is 1:1 with the
    trigger table but defines data specific information.  It could be e.g., a time
    depended estimate of data quality and/or detector sensitivity.  A fourth table
    called "trigger_map" will be automatically made by this class to define the
    relationships.

    NOTE: according to documentation:
    https://www.sqlite.org/lang_createtable.html#rowid, the primary keys defined in
    the schema all follow the convention that they will be an alias for the built
    in rowid.

    Parameters:
    ===========

    config: dict
        A dictionary (just the output of yaml.load) defining the custom user schema
    dbname: str
        The database name. If it exists it will be loaded, if not it will be created.  Default ":memory:"
    """

    config: dict = None
    dbname: str = ":memory:"

    REQUIRED_TABLES = set(("data", "trigger", "event"))

    def __post_init__(self):
        """
        Setup the database, row factory and schema
        """
        self.db, self.schema = self.connect(self.config, self.dbname)
        self.db.row_factory = sqlite3.Row
        self.default_cursor = self.db.cursor()
        sqlite3.register_adapter(np.int32, lambda val: int(val))
        sqlite3.register_adapter(np.int64, lambda val: int(val))
        sqlite3.register_adapter(np.float32, lambda val: float(val))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        """
        Make sure the DB is committed if exiting
        """
        self.flush()

    def flush(self):
        """
        Commit the DB results. This will generally only be done if asked. An exception is when the initial structure is set up for a new db
        """
        self.db.commit()

    def to_file(self, filename: str):
        """
        Save in-memory database to file
        """
        self.flush()
        self.db.execute(f"vacuum main into '{filename}'")

    def __insert_dict(self, t, d, cursor=None, extra=None):
        cursor = cursor or self.default_cursor
        if isinstance(d, dict):
            # dictionaries
            columns = tuple(d.keys())
            values = tuple(d.values())
        else:
            # numpy custom dtypes
            columns = d.dtype.names
            values = tuple(d)

        if extra is not None:
            columns += tuple(extra)
            values += tuple(extra.values())

        sql = "INSERT INTO %s(%s) VALUES (%s);" % (
            t,
            ",".join(columns),
            ",".join(["?"] * (len(columns))),
        )
        cursor.execute(sql, values)
        return cursor

    def insert_static(self, d, cursor=None):
        """
        This is a method to insert list of dictionarys of static data, e.g.,

        d = {"filter": [{"col1":<value1>,...}, {"col1":<value2>,...}]}
        """

        cursor = cursor or self.default_cursor
        # FIXME do any sort of sanity checking
        for t, td in d.items():
            for di in td:
                self.__insert_dict(t, di, cursor)

    def insert_events(self, d):
        """
        M: number of events
        N: number of ifos

        Required format
        {"data": [{...} x N],
         "trigger": [[{...} x N] x M],
         "event": [{...} x M],
        }

        NOTE: this method modifies the trigger and event dictionaries to add
        references to internal keys.  If you don't want that behavior save a copy
        before you insert or otherwise deal with it.
        """
        assert not (set(d) - set(("data", "trigger", "event")))
        data = d["data"]
        event = d["event"]
        trigger = d["trigger"]

        N = len(data)
        M = len(event)

        data_ids = [self.__insert_dict("data", data[n]).lastrowid for n in range(N)]

        for m in range(M):
            event_id = self.__insert_dict("event", event[m]).lastrowid
            for n in range(N):
                trig_dict = trigger[m][n]
                if trig_dict is not None:
                    trig_dict["__data_id"] = data_ids[n]
                    trigger_id = self.__insert_dict(
                        "trigger",
                        trig_dict,
                    ).lastrowid
                    self.__insert_dict(
                        "trigger_map",
                        {"__event_id": event_id, "__trigger_id": trigger_id},
                    )

    def insert_event(self, d):
        """
        Required format
        {"data": [{...}, ...],
         "trigger": [{...}, ...],
         "event": {...}
        }

        Furthermore, data and trigger must have the same length and be 1:1.

        NOTE: this method modifies the trigger and event dictionaries to add
        references to internal keys.  If you don't want that behavior save a copy
        before you insert or otherwise deal with it.
        """
        assert not (set(d) - set(("data", "trigger", "event")))
        event_id = self.__insert_dict("event", d["event"]).lastrowid
        for n, r in enumerate(d["data"]):
            data_id = self.__insert_dict("data", r).lastrowid
            trigger_id = self.__insert_dict(
                "trigger", d["trigger"][n], extra={"__data_id": data_id}
            ).lastrowid
            self.__insert_dict(
                "trigger_map", {"__event_id": event_id, "__trigger_id": trigger_id}
            )

    def get_events(self, ignore_automatic = False):
        """
        A generator to return a dictionary of all the information about an event
        """
        # FIXME
        def del_automatic(d):
           return {k: v for k, v in d.items() if not k.startswith("__")}

        cursor1 = self.db.cursor()
        cursor2 = self.db.cursor()
        cursor3 = self.db.cursor()
        cursor4 = self.db.cursor()
        for row in cursor1.execute("SELECT * FROM event;"):
            out = {"event": dict(row)}
            # out['simulation'] = dict(cursor2.execute("SELECT * FROM simulation WHERE __simulation_id == ?", (out['event']['__simulation_id'],)).fetchone())
            out["trigger"] = [
                dict(x)
                for x in cursor3.execute(
                    "SELECT * FROM trigger JOIN trigger_map ON trigger.__trigger_id == trigger_map.__trigger_id WHERE trigger_map.__event_id == ?",
                    (out["event"]["__event_id"],),
                )
            ]
            out["data"] = [
                dict(
                    cursor4.execute(
                        "SELECT data.* FROM data JOIN trigger ON trigger.__data_id == data.__data_id WHERE trigger.__trigger_id == ?",
                        (t["__trigger_id"],),
                    ).fetchone()
                )
                for t in out["trigger"]
            ]
            if ignore_automatic:
                out["event"] = del_automatic(out["event"])
                out["data"] = [del_automatic(x) for x in out["data"]]
                out["trigger"] = [del_automatic(x) for x in out["trigger"]]
            yield out

    @classmethod
    def db_schema(cls, db):
        """
        Return the current schema in the database
        """
        return {
            n: s
            for n, s in db.cursor().execute(
                "SELECT name, sql FROM sqlite_master WHERE type='table';"
            )
        }

    @classmethod
    def load_schema_from_config(cls, config):
        """
        Load the user schema from a config file, then

        1) Validate that the required tables are present
        2) Add a new "trigger_map" table.
        3) Merge the BASE SCHEMA (class defined special column names and relationships) into the user schema

        return the merged schema.

        """
        with open(config) as f:
            user_schema = yaml.safe_load(f)
        assert not (cls.REQUIRED_TABLES - set(user_schema))
        for t in user_schema:
            for c in user_schema[t]["columns"]:
                if "constraints" not in c:
                    c["constraints"] = ""
        return user_schema

    @classmethod
    def connect(cls, config, dbname):
        """
        This class method allows a user to connect to an sqlite database.  In
        some ways, it is similar to the sqlite3.connect() function, but it adds schema
        validation and initializes an empty database.  It also returns the schema
        dictionary that was applied to the DB.
        """

        def init_tables(__schema, __db):
            def column(c):
                return "%s %s %s" % (c["name"], c["type"], c["constraints"])

            def foreign_keys(table, relationships):
                x = [
                    "FOREIGN KEY (%s) REFERENCES %s(%s)" % (c, t, c)
                    for d in relationships
                    for t, c in d.items()
                ]
                return x

            for t in __schema:
                fs = [column(c) for c in __schema[t]["columns"]]
                fs += foreign_keys(t, __schema[t]["relationships"])
                q = "CREATE TABLE IF NOT EXISTS %s (%s)" % (t, ", ".join(fs))
                __db.cursor().execute(q)

            __db.commit()

        def new_db(_schema, _dbname=":memory:"):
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

    @property
    def static_tables_and_columns(self):
        return {t: [c['name'] for c in v['columns']] for t,v in self.schema.items() if v['static']}

    def __iadd__(self, other):
        for table_name, column_names in self.static_tables_and_columns.items():
            rows = select_data_from_db(other.db.cursor(), table_name)
            insert_ignore(self.db.cursor(), table_name, rows, column_names)
        for event in other.get_events(ignore_automatic=True):
            self.insert_event(event)
        self.db.commit()
        return self

    def cluster(self, win_in_sec = 1.0, column = "network_snr"):
        """
        Cluster the current database by events that maximize "column" within a fixed time window of "win_in_sec"
        """
        # Actually does the clustering
        self.db.cursor().execute(f"CREATE TEMPORARY TABLE event_ids_to_save AS SELECT __event_id, floor(time*1e-9/{win_in_sec}) AS tid, max({column}) FROM event GROUP BY tid;")

        # Delets all the stuff that doesn't survive clustering
        self.db.cursor().execute(f"CREATE TEMPORARY TABLE trigger_ids_to_delete AS SELECT __trigger_id FROM trigger_map WHERE __event_id NOT IN (SELECT __event_id FROM event_ids_to_save)")
        self.db.cursor().execute("DELETE FROM event WHERE __event_id NOT IN (SELECT __event_id FROM event_ids_to_save)")
        self.db.cursor().execute("DELETE FROM trigger WHERE __trigger_id IN (SELECT __trigger_id FROM trigger_ids_to_delete)")
        self.db.cursor().execute("DELETE FROM trigger_map WHERE __trigger_id IN (SELECT __trigger_id FROM trigger_ids_to_delete)")
        self.db.cursor().execute("DELETE FROM data WHERE __data_id NOT IN (SELECT __data_id FROM trigger)")
        self.db.cursor().execute("DROP TABLE event_ids_to_save")
        self.db.cursor().execute("DROP TABLE trigger_ids_to_delete")
        self.db.commit()
        self.db.cursor().execute("VACUUM;")

# Function to select data from the first database
def select_data_from_db(cursor, table_name):
    # Select all rows from the specified table
    cursor.execute(f"SELECT * FROM {table_name}")
    rows = cursor.fetchall()
    return rows

# Function to insert data into the second database
def insert_ignore(cursor, table_name, rows, column_names):

    # Prepare the SQL insert statement based on the column count
    placeholders = ", ".join(["?"] * len(column_names))
    insert_query = f"INSERT OR IGNORE INTO {table_name} ({', '.join(column_names)}) VALUES ({placeholders})"

    # Insert each row into the second database
    cursor.executemany(insert_query, rows)
