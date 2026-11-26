"""Benchmark preparation and evaluation utilities.

These modules implement the dataset construction (Ambrosia CSV parsing, AmbiQT synthetic
databases and schema dumps) and the execution-based evaluation protocol used in the paper.
They are kept close to the reference implementations so that reported numbers stay
comparable; everything above them in the package is a thin, typed facade.
"""
import os
import json

from tqdm import tqdm
import random

from .db_utils import check_and_modify_names, create_db, db_to_text, dump_database, dump_database_raw, dump_database_split, dump_database_agg, merge_all_insert_statements_ambiqt

def read_ambiqt(root_directory="data/", output_dir="database_syn", split="validation", make_different_values=False, syn_types=["column", "table"], sample_size=None, skip_processing=False):
    dataset = []

    syn_database_path = os.path.join(root_directory, f"AmbiQT/db-content/{output_dir}")
    if not os.path.exists(syn_database_path):
        os.mkdir(syn_database_path)

    # --- Stage 1: collect all metadata (lightweight) ---
    candidates = []

    for syn_type in syn_types:
        if syn_type == "table": dir_name = "tbl-synonyms"
        elif syn_type == "column": dir_name = "col-synonyms"
        elif syn_type == "split": dir_name = "tbl-split"
        elif syn_type == "agg": dir_name = "tbl-agg"
        else: continue

        file_path = os.path.join(root_directory, "AmbiQT/benchmark", dir_name, f"{split}.json")
        if not os.path.exists(file_path): continue

        cur_syn_val = json.load(open(file_path))
        for ex in cur_syn_val:
            candidates.append({"syn_type": syn_type, "data": ex})

    # --- Stage 2: sample ahead of time (sampling) ---
    if sample_size is not None and sample_size < len(candidates):
        # Preload extra data to offset rows dropped by filter_gold
        oversample_size = int(sample_size * 2.0)
        target_size = min(oversample_size, len(candidates))
        random.shuffle(candidates)
        candidates = candidates[:target_size]
        print(f"Lazy Loading: Pre-sampled {len(candidates)} examples")

    # --- Stage 3: generate databases on demand (heavyweight) ---
    db_dumps = {}

    if skip_processing:
        print("🚀 Skipping AmbiQT database processing (using existing files)...")

    # When skip_processing is True, skip the detailed tqdm display here (or make it faster)
    iterator = tqdm(candidates, desc="Processing AmbiQT Databases", dynamic_ncols=True) if not skip_processing else candidates

    for item in iterator:
        syn_type = item["syn_type"]
        ex = item["data"]

        if syn_type == "table" or syn_type == "column":
            db_id = ex['db_id']
            synonyms = ex['extra_table_map'] if syn_type == "table" else ex['extra_map']

            # [Fix 1]: keep the original table name instead of relying on split reconstruction
            original_tbl_name = list(synonyms.keys())[0]

            nl_synonyms = []

            # Prepare data (fast; run it even when skipping so variable state stays correct)
            if syn_type != "table":
                col_name = list(synonyms[original_tbl_name].keys())[0]

                # Extract NL synonyms
                nl_synonyms = [db_to_text(val) for val in synonyms[original_tbl_name][col_name]]

                # Rewrite synonyms for table creation (safely use original_tbl_name)
                synonyms[original_tbl_name][col_name] = [check_and_modify_names(val) for val in synonyms[original_tbl_name][col_name]]

                # Build the new ID (note: syn_name is only an ID string here)
                syn_name = f"{original_tbl_name}_{col_name}"
            else:
                nl_synonyms = [db_to_text(val) for val in synonyms[original_tbl_name]]
                synonyms[original_tbl_name] = [check_and_modify_names(val) for val in synonyms[original_tbl_name]]
                syn_name = original_tbl_name

            # Build paths
            new_db_id = f"{db_id}_{syn_type}_{syn_name}"
            syn_db_path = os.path.join(syn_database_path, new_db_id)
            if not os.path.exists(syn_db_path): os.makedirs(syn_db_path, exist_ok=True)
            syn_db_path = os.path.join(syn_db_path, new_db_id + ".sqlite")

            current_dump = ""

            if skip_processing:
                # [Skip mode]: leave the dump empty and assume the file exists
                db_dumps[new_db_id] = ""
                current_dump = ""
            else:
                # [Normal mode]: run the expensive dump operation
                db_path = os.path.join(root_directory, "AmbiQT/db-content/database", db_id, db_id + '.sqlite')

                if os.path.exists(syn_db_path):
                    if new_db_id not in db_dumps:
                        syn_sql_dump = dump_database_raw(syn_db_path)
                        db_dumps[new_db_id] = merge_all_insert_statements_ambiqt(syn_sql_dump)
                else:
                    if new_db_id not in db_dumps:
                        # synonyms has already been updated correctly above; pass it directly
                        syn_sql_dump = dump_database(db_path, synonyms, syn_type, make_different_values=make_different_values)
                        db_dumps[new_db_id] = merge_all_insert_statements_ambiqt(syn_sql_dump)

                    if not os.path.exists(syn_db_path):
                        create_db(syn_db_path, db_dumps[new_db_id])

                current_dump = db_dumps[new_db_id]

            dataset.append({
                "db_file": syn_db_path,
                "db_dump": current_dump,
                "syn_type": syn_type,
                "question": ex["question"],
                "gold_queries": [ex["query1"], ex["query2"]],
                "is_ambiguous": True,
                "nl_synonyms": nl_synonyms
            })

        elif syn_type == "split":
            db_id = ex['db_id']
            split_map = ex['split_map']
            tbl1 = list(ex['split_map'].keys())[0]
            tbl2 = list(ex['split_map'].values())[0]
            split_map_str = f"{tbl1}_{tbl2}"

            new_db_id = f"{db_id}_{syn_type}_{split_map_str}"
            syn_db_path = os.path.join(syn_database_path, new_db_id)
            if not os.path.exists(syn_db_path): os.makedirs(syn_db_path, exist_ok=True)
            syn_db_path = os.path.join(syn_db_path, new_db_id + ".sqlite")

            current_dump = ""
            if skip_processing:
                db_dumps[new_db_id] = ""
                current_dump = ""
            else:
                db_path = os.path.join(root_directory, "AmbiQT/db-content/database", db_id, db_id + '.sqlite')
                if os.path.exists(syn_db_path):
                    if new_db_id not in db_dumps:
                        syn_sql_dump = dump_database_raw(syn_db_path)
                        db_dumps[new_db_id] = merge_all_insert_statements_ambiqt(syn_sql_dump)
                else:
                    syn_sql_dump = dump_database_split(db_path, split_map, ex["schema_without_content"])
                    db_dumps[new_db_id] = merge_all_insert_statements_ambiqt(syn_sql_dump)
                    if not os.path.exists(syn_db_path):
                        create_db(syn_db_path, db_dumps[new_db_id])
                current_dump = db_dumps[new_db_id]

            dataset.append({
                "db_file": syn_db_path,
                "db_dump": current_dump,
                "syn_type": syn_type,
                "question": ex["question"],
                "gold_queries": [ex["query1"], ex["query2"]],
                "is_ambiguous": True,
                "split_map": split_map
            })

        elif syn_type == "agg":
            db_id = ex['db_id']
            tbl1 = ex["new_table_name"]
            tbl2 = "_".join(ex['all_cols'])
            split_map_str = f"{tbl1}_{tbl2}"

            new_db_id = f"{db_id}_{syn_type}_{split_map_str}"
            syn_db_path = os.path.join(syn_database_path, new_db_id)
            if not os.path.exists(syn_db_path): os.makedirs(syn_db_path, exist_ok=True)
            syn_db_path = os.path.join(syn_db_path, new_db_id + ".sqlite")

            current_dump = ""
            if skip_processing:
                db_dumps[new_db_id] = ""
                current_dump = ""
            else:
                db_path = os.path.join(root_directory, "AmbiQT/db-content/database", db_id, db_id + '.sqlite')
                if os.path.exists(syn_db_path):
                    if new_db_id not in db_dumps:
                        syn_sql_dump = dump_database_raw(syn_db_path)
                        db_dumps[new_db_id] = merge_all_insert_statements_ambiqt(syn_sql_dump)
                else:
                    syn_sql_dump = dump_database_agg(db_path, ex["schema_without_content"], ex["all_raw_cols"], ex["all_cols"], ex["new_table_name"])
                    db_dumps[new_db_id] = merge_all_insert_statements_ambiqt(syn_sql_dump)
                    if not os.path.exists(syn_db_path):
                        create_db(syn_db_path, db_dumps[new_db_id])
                current_dump = db_dumps[new_db_id]

            dataset.append({
                "db_file": syn_db_path,
                "db_dump": current_dump,
                "syn_type": syn_type,
                "question": ex["question"],
                "gold_queries": [ex["query1"], ex["query2"]],
                "is_ambiguous": True
            })

    return dataset


def fix_dataset_dbs(dataset, root_directory="data/", output_dir="database_syn_eval"):
    # Keep this function as is; it mainly validates and repairs paths
    syn_database_path = os.path.join(root_directory, f"AmbiQT/db-content/{output_dir}")
    if not os.path.exists(syn_database_path):
        os.mkdir(syn_database_path)

    all_synonyms_col = json.load(open(os.path.join(root_directory, f"AmbiQT/benchmark/col-synonyms/two_col_synonyms.json"), "r"))
    all_synonyms_tbl = json.load(open(os.path.join(root_directory, f"AmbiQT/benchmark/tbl-synonyms/two_tbl_synonyms.json"), "r"))

    db_dumps = {}

    new_dataset = []
    for example in tqdm(dataset, desc="Fixing Dataset DBs", dynamic_ncols=True): # add a desc for readability
        try:
            db_id_splitted = example["db_file"].replace(".sqlite", "").split("/")[-1]

            if "_column_" in db_id_splitted:
                db_id_splitted = db_id_splitted.split("_column_")
                db_id = db_id_splitted[0]
                syn_type = "column"

                db_id_splitted = db_id_splitted[1].split("_")
                syn_name = db_id_splitted[0]
                col_name = '_'.join(db_id_splitted[1:])
                all_synonyms = all_synonyms_col
            elif "_table_" in db_id_splitted:
                db_id_splitted = db_id_splitted.split("_table_")
                db_id = db_id_splitted[0]
                syn_type = "table"

                syn_name = db_id_splitted[1]
                all_synonyms = all_synonyms_tbl
            elif "_split_" in db_id_splitted:
                example["db_dump_original"] = example["db_dump"]
                new_dataset.append(example)
                continue
            elif "_agg_" in db_id_splitted:
                example["db_dump_original"] = example["db_dump"]
                new_dataset.append(example)
                continue
            else:

                # raise RuntimeError
                continue

            all_synonyms_db = {}
            if db_id not in all_synonyms: continue

            for key, val in all_synonyms[db_id].items():
                if isinstance(val, dict):
                    all_synonyms_db[key.lower()] = {}
                    for key2, val2 in val.items():
                        all_synonyms_db[key.lower()][key2.lower()] = [x.lower() for x in val2]
                else:
                    all_synonyms_db[key.lower()] = [x.lower() for x in val]

            # This duplicates read_ambiqt a little, but it is safe in the fix stage because it re-parses here
            if syn_type == "column":
                if syn_name not in all_synonyms_db:
                    for tbl_name in all_synonyms_db.keys():
                        if tbl_name.startswith(syn_name + "_"):
                            tbl_name_short = tbl_name[len(syn_name + "_"):]
                            if col_name.startswith(tbl_name_short):
                                syn_name_full = f"{syn_name}_{col_name}"
                                syn_name = tbl_name
                                col_name = syn_name_full[len(syn_name + "_"):]
                                break

                if syn_name in all_synonyms_db and col_name in all_synonyms_db[syn_name]:
                    all_synonyms_db[syn_name][col_name] = [check_and_modify_names(val) for val in all_synonyms_db[syn_name][col_name]]
            elif syn_type == "table":
                 if syn_name in all_synonyms_db:
                    all_synonyms_db[syn_name] = [check_and_modify_names(val) for val in all_synonyms_db[syn_name]]


            if syn_type == "column":
                if syn_name in all_synonyms_db and col_name in all_synonyms_db[syn_name]:
                    synonyms = {syn_name: {col_name: all_synonyms_db[syn_name][col_name]}}
                else: continue
            else:
                if syn_name in all_synonyms_db:
                    synonyms = {syn_name: all_synonyms_db[syn_name]}
                else: continue

            db_path = os.path.join(root_directory, "AmbiQT/db-content/database", db_id, db_id + '.sqlite')
            new_db_id = f"{db_id}_{syn_type}_{syn_name}"
            new_db_id += f"_{col_name}" if syn_type == "column" else ""

            syn_db_path = os.path.join(syn_database_path, new_db_id)
            if not os.path.exists(syn_db_path):
                os.mkdir(syn_db_path)
            syn_db_path = os.path.join(syn_db_path, new_db_id + ".sqlite")

            if os.path.exists(syn_db_path):
                if new_db_id not in db_dumps:
                    syn_sql_dump = dump_database_raw(syn_db_path)
                    db_dumps[new_db_id] = merge_all_insert_statements_ambiqt(syn_sql_dump)
            else:
                if new_db_id not in db_dumps:
                    syn_sql_dump = dump_database(db_path, synonyms, syn_type, make_different_values=True)
                    db_dumps[new_db_id] = merge_all_insert_statements_ambiqt(syn_sql_dump)

                if not os.path.exists(syn_db_path):
                    create_db(syn_db_path, db_dumps[new_db_id])

            example["db_file"] = syn_db_path
            example["db_dump_original"] = example["db_dump"]
            example["db_dump"] = db_dumps[new_db_id]
            new_dataset.append(example)
        except Exception as e:
            # print(f"Fix failed for {example.get('db_file')}: {e}")
            pass

    return new_dataset
