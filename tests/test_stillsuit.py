#!/usr/bin/env python3
import pprint
import stillsuit
import random


def test_stillsuit_fake_cbc():
    random.seed(10191)
    out = fakedb(config="config/fake_cbc.yaml")
    test_data = {
        "event": {
            "likelihood": 0.2485803984798428,
            "far": 0.6809778196744347,
            "__event_id": 1,
        },
        #'__simulation_id': 24},
        #'simulation': {'ra': 0.7028641432570979,
        #               'dec': 0.037186475201419045,
        #               '__simulation_id': 24},
        "trigger": [
            {
                "snr": 0.004201428864912482,
                "phase": 0.04861265079944732,
                "time": 10,
                "__trigger_id": 1,
                "__filter_id": 54,
                "__data_id": 1,
                "__trigger_map_id": 1,
                "__event_id": 1,
            },
            {
                "snr": 0.8597291469752321,
                "phase": 0.19405431047845634,
                "time": 5,
                "__trigger_id": 2,
                "__filter_id": 11,
                "__data_id": 2,
                "__trigger_map_id": 2,
                "__event_id": 1,
            },
            {
                "snr": 0.4444717560690268,
                "phase": 0.044000629788748635,
                "time": 1,
                "__trigger_id": 3,
                "__filter_id": 64,
                "__data_id": 3,
                "__trigger_map_id": 3,
                "__event_id": 1,
            },
        ],
        "data": [
            {
                "ifo": "blah",
                "horizon": 0.6927313221870759,
                "noise_power": 0.6432957271627736,
                "__data_id": 1,
            },
            {
                "ifo": "blah",
                "horizon": 0.7641240198033313,
                "noise_power": 0.5513371781688208,
                "__data_id": 2,
            },
            {
                "ifo": "blah",
                "horizon": 0.0716832957116057,
                "noise_power": 0.3495958402696425,
                "__data_id": 3,
            },
        ],
    }
    assert test_data == out


def test_stillsuit_fake():
    random.seed(10191)
    out = fakedb(config="config/fake.yaml")
    test_data = {
        "event": {
            "fe1": 0.3556354315019554,
            "fe2": 0.9564181618698584,
            "__event_id": 1,
            "__simulation_id": 35,
        },
        "simulation": {"fs1": "blah", "fs2": 0.739421262765269, "__simulation_id": 35},
        "trigger": [
            {
                "ft1": 0.30516101404227414,
                "ft2": 0.161367343075694,
                "ft3": 9,
                "__trigger_id": 1,
                "__filter_id": 8,
                "__data_id": 1,
                "__trigger_map_id": 1,
                "__event_id": 1,
            },
            {
                "ft1": 0.4793808038810702,
                "ft2": 0.3265439339897587,
                "ft3": 3,
                "__trigger_id": 2,
                "__filter_id": 71,
                "__data_id": 2,
                "__trigger_map_id": 2,
                "__event_id": 1,
            },
            {
                "ft1": 0.5921578452889293,
                "ft2": 0.6620211440125963,
                "ft3": 10,
                "__trigger_id": 3,
                "__filter_id": 45,
                "__data_id": 3,
                "__trigger_map_id": 3,
                "__event_id": 1,
            },
        ],
        "data": [
            {"fd1": "blah", "fd2": 0.8374670549904297, "__data_id": 1},
            {"fd1": "blah", "fd2": 0.6857939294742598, "__data_id": 2},
            {"fd1": "blah", "fd2": 0.4904850243758351, "__data_id": 3},
        ],
    }
    assert test_data == out


def fake_value(c):
    if c["type"] == "REAL":
        return random.random()
    if c["type"] == "TEXT":
        return "blah"
    if c["type"] == "INTEGER":
        return random.randint(0, 10)


def fake_row(table, extra={}):
    out = {
        c["name"]: fake_value(c)
        for c in table["columns"]
        if not c["name"].startswith("__")
    }
    out.update(extra)
    return out


# def fakedb(config = "config/fake.yaml", dbname = ":memory:"):
def fakedb(config="config/fake_cbc.yaml", dbname=":memory:"):

    with stillsuit.StillSuit(config=config, dbname=dbname) as out:
        # Insert 100 fake filters, e.g., cbc templates
        for n in range(100):
            out.insert_static({"filter": fake_row(out.schema["filter"])})

        # Insert 200 fake simulations, e.g,. cbc waveform parameter rows
        # for n in range(200):
        #   out.insert_static({"simulation": fake_row(out.schema['simulation'])})

        # get filter and simulation ids
        filter_ids = out.default_cursor.execute(
            "SELECT __filter_id FROM filter;"
        ).fetchall()
        # simulation_ids = out.default_cursor.execute("SELECT __simulation_id FROM simulation;").fetchall()

        # Insert 1,000 fake events, e.g., the results of a CBC search
        for n in range(1):
            # print('fake row',[fake_row(out.schema['data']) for x in range(3)])
            # print('fake row',[fake_row(out.schema['trigger'], extra={"__filter_id": random.choices(filter_ids)[0][0]}) for x in range(3)])
            out.insert_event(
                {
                    "data": [fake_row(out.schema["data"]) for x in range(3)],
                    "trigger": [
                        fake_row(
                            out.schema["trigger"],
                            extra={"__filter_id": random.choices(filter_ids)[0][0]},
                        )
                        for x in range(3)
                    ],
                    "event": fake_row(
                        out.schema["event"],  # extra = {
                        # "__simulation_id": random.choices(simulation_ids)[0][0],
                        # }
                    ),
                }
            )
        # Retreive the events from the DB
        for n, row in enumerate(out.get_events()):
            pprint.pp(row)

        return row


if __name__ == "__main__":
    # "loading a nonsense fake schema"
    # test_stillsuit_fake()
    "loading a stripped down CBC search schema"
    test_stillsuit_fake_cbc()
