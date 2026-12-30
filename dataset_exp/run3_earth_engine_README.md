# Earth Engine for run 4

`run3_extract_measures.py` reads Earth Engine with a service account key in `secrets/gee_key.json` (a sample with the fields it needs: `secrets/gee_key.example.json`). The key's `client_email` is the account and its `project_id` the Cloud project: every computation runs there, and the wind limit map (the 98th percentile of daily maximum 10 m wind, 1991-2020) is saved there as `projects/<project_id>/assets/storms_datasets/era5_wind10m_dailymax_p98_1991_2020`. Earth Engine counts quota per project, not per key.

Do the five steps in order, signed in with the Google account that will own the project. In the links, replace `<project_id>` with the project's ID; each step ends with a check.

## 1. Cloud project

1. Create the project on the [new project form](https://console.cloud.google.com/projectcreate): give a name, leave the location as it is, and click **Create**.
2. Note the **Project ID** (for example `my-storms-123456`): the display name is shown in the console, but the ID is what the key and the asset paths use.

Check: the project is listed with its ID on the [project list](https://console.cloud.google.com/cloud-resource-manager), and its [dashboard](https://console.cloud.google.com/home/dashboard?project=<project_id>) opens.

## 2. Earth Engine registration

1. Fill in the [Earth Engine registration form](https://code.earthengine.google.com/register): **Use with a Cloud project**, then **Unpaid usage** and **Academia & Research** (noncommercial), select the project, and describe the work (the storm disaster database), then confirm.
2. Enable the API on the [Earth Engine API page](https://console.cloud.google.com/apis/library/earthengine.googleapis.com?project=<project_id>): **Enable**.

Check: the [Earth Engine page of the project](https://console.cloud.google.com/earth-engine?project=<project_id>) shows the project as registered for noncommercial use, the [enabled APIs list](https://console.cloud.google.com/apis/dashboard?project=<project_id>) holds the Google Earth Engine API, and, after step 4, its check prints `REGISTERED_NOT_COMMERCIALLY`.

## 3. Service account and key

1. Create the account on the [service accounts page](https://console.cloud.google.com/iam-admin/serviceaccounts/create?project=<project_id>): name it (for example `earth-engine-service-account`), **Create and continue**, skip the optional steps, **Done**.
2. On the [service accounts list](https://console.cloud.google.com/iam-admin/serviceaccounts?project=<project_id>), click the account, tab **Keys**, **Add key** → **Create new key** → **JSON** → **Create**. The file is downloaded once only.
3. Save it as `secrets/gee_key.json` (git ignores everything in `secrets/` but the README, the `.gitignore` and the sample). Never commit it or paste it anywhere public; a leaked key is deleted on the same tab.

Check: on the [service accounts list](https://console.cloud.google.com/iam-admin/serviceaccounts?project=<project_id>) the account is **Enabled** and its **Key ID** is `private_key_id` in `secrets/gee_key.json`.

If **Create new key** is refused, the [organization policy](https://console.cloud.google.com/iam-admin/orgpolicies/iam-disableServiceAccountKeyCreation?project=<project_id>) `iam.disableServiceAccountKeyCreation` blocks keys and an organization admin must lift it. An account holds at most 10 keys.

## 4. IAM roles

1. On the [IAM page](https://console.cloud.google.com/iam-admin/iam?project=<project_id>), click **Grant access**.
2. Principal: the account's email, exactly as `client_email` in the key (`<name>@<project_id>.iam.gserviceaccount.com`); not the Firebase or default compute accounts the project may also have.
3. Roles: **Earth Engine Resource Writer** (`roles/earthengine.writer`, to save the wind limit map; **Earth Engine Resource Viewer** only reads) and **Service Usage Consumer** (`roles/serviceusage.serviceUsageConsumer`). **Save**.

Roles are granted on the IAM page; the **Permissions** tab of the service accounts page sets who may use the account, not what it may do. A new role can take a few minutes to apply.

Check: on the [IAM page](https://console.cloud.google.com/iam-admin/iam?project=<project_id>), **View by principals** shows the account's row with both roles. Then, from the repository root (prints the registration and a wind value):

```bash
uv run python -c "import json,ee; k=json.load(open('secrets/gee_key.json')); ee.Initialize(credentials=ee.ServiceAccountCredentials(k['client_email'],'secrets/gee_key.json'), project=k['project_id']); print(ee.data.getProjectConfig()['registrationState'], ee.Image('ECMWF/ERA5/HOURLY/19910101T00').select('u_component_of_wind_10m').reduceRegion(ee.Reducer.mean(), ee.Geometry.Point([120,15]).buffer(50000), 27830).getInfo())"
```

## 5. Asset folder

1. Open the [Code Editor](https://code.earthengine.google.com) and select the project at the top right (by its display name; its ID is shown beside it).
2. Tab **Assets** (left panel) → **NEW** → **Folder**, named `storms_datasets` (asset IDs take no spaces). Opening **Assets** with the project selected also sets up the project's asset storage: until then the account is told `Asset "projects/<project_id>/assets" not found`, even with the right roles.
3. Leave the folder empty: run 4 writes the wind limit map into it.

Deleting or renaming a folder in the Code Editor deletes the images in it, with no trash; check which project is selected before changing assets.

Check: under **Cloud Assets** in the [Code Editor](https://code.earthengine.google.com) (refresh the panel) the folder is listed; then the account sees it and can write in it (creates and deletes a test folder):

```bash
uv run python -c "import json,ee; k=json.load(open('secrets/gee_key.json')); p=k['project_id']; ee.Initialize(credentials=ee.ServiceAccountCredentials(k['client_email'],'secrets/gee_key.json'), project=p); print(ee.data.listAssets({'parent':f'projects/{p}/assets'})); t=f'projects/{p}/assets/storms_datasets/_write_test'; ee.data.createAsset({'type':'FOLDER'}, t); ee.data.deleteAsset(t); print('write OK')"
```

## Running run 4

```bash
uv run python dataset_exp/run3_extract_measures.py
```

The first run, without the wind limit map, starts its export (a few hours on Google's servers) and stops with `Wind 98th percentile export started`. Follow it on the [task manager](https://code.earthengine.google.com/tasks) or the Code Editor's **Tasks** tab; run 4 again when the task is **Completed** and the map is in `storms_datasets`. It then reads the storms, deadliest first, and resumes from `datasets/linked/gee_features.csv` if stopped. Usage and limits are on the project's [Earth Engine quota page](https://console.cloud.google.com/iam-admin/quotas?project=<project_id>&service=earthengine.googleapis.com).
