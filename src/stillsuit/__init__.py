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

        d = [{"filter":{"col1":<value1>,...}}, {"filter":{"col1":<value2>,...}}]
        """

        cursor = cursor or self.default_cursor
        # FIXME do any sort of sanity checking
        for t, td in d.items():
            self.__insert_dict(t, td, cursor)

    def insert_events_np_bulk(self, d):
        """
        M: number of events
        N: number of ifos

        Required format
        {"data": (N,),
         "trigger": (M, N),
         "event": (M,)
        }
        """
        assert not (set(d) - set(("data", "trigger", "event")))
        data_ids = []
        N = d["data"].shape[0]
        M = d["event"].shape[0]

        cursor = self.default_cursor

        columns = d["data"].dtype.names
        sql = "INSERT INTO %s(%s) VALUES (%s) ;" % (
            "data",
            ",".join(columns),
            ",".join(["?"] * (len(columns))),
        )
        cursor.executemany(sql, d["data"])
        cursor.execute("SELECT last_insert_rowid()")
        last_id = cursor.lastrowid
        data_id = np.tile(np.arange(last_id - N, last_id) + 1, M)

        columns = d["event"].dtype.names
        sql = "INSERT INTO %s(%s) VALUES (%s) ;" % (
            "event",
            ",".join(columns),
            ",".join(["?"] * (len(columns))),
        )
        cursor.executemany(sql, d["event"])
        cursor.execute("SELECT last_insert_rowid()")
        last_id = cursor.lastrowid
        event_id = np.repeat(np.arange(last_id - M, last_id) + 1, N)

        # reduce non-coinc triggers
        trigger = d["trigger"].flatten()
        data_id = data_id[trigger["snr"] != -1]
        event_id = event_id[trigger["snr"] != -1]
        trigger = trigger[trigger["snr"] != -1]

        trigger["__data_id"] = data_id
        columns = d["trigger"].dtype.names
        sql = "INSERT INTO %s(%s) VALUES (%s);" % (
            "trigger",
            ",".join(columns),
            ",".join(["?"] * (len(columns))),
        )
        cursor.executemany(sql, trigger)
        cursor.execute("SELECT last_insert_rowid()")
        last_id = cursor.lastrowid
        trigger_id = np.arange(last_id - trigger.shape[0], last_id) + 1

        columns = ("__event_id", "__trigger_id")
        sql = "INSERT INTO %s(%s) VALUES (%s);" % (
            "trigger_map",
            ",".join(columns),
            ",".join(["?"] * (len(columns))),
        )
        self.default_cursor.executemany(sql, np.stack([event_id, trigger_id]).T)

    def insert_events_np(self, d):
        """
        M: number of events
        N: number of ifos

        Required format
        {"data": (N,),
         "trigger": (M, N),
         "event": (M,)
        }

        NOTE: this method modifies the trigger and event dictionaries to add
        references to internal keys.  If you don't want that behavior save a copy
        before you insert or otherwise deal with it.
        """
        assert not (set(d) - set(("data", "trigger", "event")))
        data_ids = []
        N = d["data"].shape[0]
        M = d["event"].shape[0]
        for n in range(N):
            data_id = self.__insert_dict("data", d["data"][n]).lastrowid
            data_ids.append(data_id)

        for m in range(M):
            event_id = self.__insert_dict("event", d["event"][m]).lastrowid
            for n in range(N):
                if d["trigger"][n][m]["snr"] != -1:
                    trigger_id = self.__insert_dict(
                        "trigger", d["trigger"][m][n], extra={"__data_id": data_ids[n]}
                    ).lastrowid
                    self.__insert_dict(
                        "trigger_map",
                        {"__event_id": event_id, "__trigger_id": trigger_id},
                    )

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

    def get_events(self):
        """
        A generator to return a dictionary of all the information about an event
        """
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
