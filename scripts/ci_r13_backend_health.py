"""R13: actual current-source backend, migration-only, empty DB, one local health GET."""
import asyncio
import hashlib
import json
import os
import secrets
import socket
import sqlite3
import stat
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STAGE = "ENTRY"
STAGES = frozenset(["ENTRY","HOST","RAW_PATHS","NATIVE_MANIFEST","MODEL_WEIGHTS","LOCAL_CONFIG","EPHEMERAL_ENV","DLL_DIR","EVENT_LOOP","AUDIT","RUNTIME_SAFETY_IMPORT","POLICY_CONFIG","PRODUCT_IMPORT","ORM_AND_SQLCIPHER_IMPORT","BASELINE","EMPTY_DB","UVICORN_LIFESPAN","HTTP_HEALTH","SERVER_SHUTDOWN","POSTCHECK","SQLITE_OPEN","SQLITE_QUERY","DONE","FONT_ASSETS"])
GUARD_LABELS = frozenset(["BACKEND_ARGS","BACKEND_BASELINE","BACKEND_CIPHER","BACKEND_DB_FILE","BACKEND_DB_NOT_FRESH","BACKEND_DRIVER_HEAD","BACKEND_EGRESS_OR_PROCESS_REFUSED","BACKEND_HEAD","BACKEND_HEALTH_CAP","BACKEND_HEALTH_HTTP","BACKEND_HEALTH_JSON","BACKEND_ISOLATION","BACKEND_LOCAL_CONFIG_REFUSED","BACKEND_MODEL_DIR","BACKEND_MODEL_PARENT","BACKEND_MODEL_WEIGHT_PRESENT","BACKEND_NATIVE_COUNT","BACKEND_NATIVE_EXACT_SET","BACKEND_NATIVE_FILE","BACKEND_NATIVE_MANIFEST","BACKEND_NATIVE_MANIFEST_HASH","BACKEND_NATIVE_MEMBER","BACKEND_NATIVE_MEMBER_HASH","BACKEND_NATIVE_PARENT","BACKEND_NOT_EMPTY","BACKEND_PANORAMIC_WEIGHT_PRESENT","BACKEND_PLAINTEXT_READABLE","BACKEND_PLAINTEXT_UNEXPECTED_ERROR","BACKEND_POLICY","BACKEND_POSTCHECK","BACKEND_RAW_PATHS","BACKEND_REPO","BACKEND_RUNNER","BACKEND_SHUTDOWN","BACKEND_STARTUP_FAILED","BACKEND_TABLES","BACKEND_TARGET","BACKEND_VERSION_LOOKUP_BLOCKED","BACKEND_FONT_ROOT","BACKEND_FONT_DISTRIBUTION","BACKEND_FONT_SOURCE","BACKEND_FONT_HASH","BACKEND_FONT_DEST","BACKEND_FONT_EXACT_SET","BACKEND_POSTCHECK_TABLES","BACKEND_POSTCHECK_AUDIT","BACKEND_POSTCHECK_VERSION_REFUSAL","BACKEND_IPV6_PROBE_PROVENANCE","BACKEND_POSTCHECK_IPV6_REFUSAL"])


def stage(value):
    global STAGE
    need(value in STAGES, "BACKEND_DIAGNOSTIC_STAGE")
    STAGE = value



# Exact publicly reviewed source files; output only the opaque ID and bounded line.
FRAME_ALLOWLIST = [["M001","backend/config.py",4121,98,"5b457d9ac46a4a776d65420a1fd37c50f3ae42f2f83154135cea2709ee15697a"],["M002","backend/core/key_material.py",2397,56,"a8f3682c1100ec05f6528767ba149f844dfd01dab655c33a8b3a97ed2e00013c"],["M003","backend/core/media_paths.py",2507,60,"8eb55c75a0c95bb49dc953e4a09fca4bf6a7220bd4c74bd758609146e58b4204"],["M004","backend/core/paths.py",1575,52,"92ce50f540eda38b45a3b08fe5cde6ca0218ad85ccc8e8c766f9c48dc6f5e8e1"],["M005","backend/core/platform.py",8478,262,"5a1a9ae65e3effc431c14b4411363faaa0657f83f41c32f44509b14c089ee8bd"],["M006","backend/core/restore_provenance.py",4677,113,"fea6e8a31ce395bd749cace39809e7fa48da52663bd4c956379e3333497284e7"],["M007","backend/core/runtime_safety.py",7091,179,"964b77494e071f3d67188cba6e2cc82bd9b59223d60776e4dc45b2403bf817d6"],["M008","backend/core/schema_runtime.py",2672,57,"2b27110fb70d05ffebb859e346070275fd7d264b4d6c2355839c582f8f7884b9"],["M009","backend/database.py",19102,445,"29ff3f80e5a08c1a764ae9c9f3c784f68d508e50c6d2c0183935a1608261881e"],["M010","backend/env_loader.py",4004,123,"e5aaea5adacc5ade95b70c6dca084154fcf53713790d1f55fdb3a42b0ca33d01"],["M011","backend/main.py",54896,1213,"78e2e44425b9c18b51b48e2f1f7277d28db6590474e0b73795fefd6919f818a6"],["M012","backend/models_document_layout.py",959,24,"95b964e41b28afddd7e33aabc2efc78a5d0e3521e49bb0c4e45e9aab0042036d"],["M013","backend/models_document_provenance_p3.py",4060,105,"185b801c2d96f44b6870a224236ce9cc65cef028725192708b83c0b2983e933c"],["M014","backend/models.py",49824,981,"67da539a00c1bb868ca2e5532dbfb3a0d2e193e15f89ea6d87730058e7ad097a"],["M015","backend/routers/__init__.py",14847,330,"c0d45e4137ecd5d81d86d109ff6bda2a5879def29d9fc211bffb4dea72bf0e22"],["M016","backend/routers/accounting.py",35260,778,"73828c79eda3b2045f1043f58aad636d6623d0253c5026baef3e34d3575b9d46"],["M017","backend/routers/admin.py",16667,420,"f6d7dceb17b719027509d454fc003e71f3a6891f4694b33ebcf8d0556c368ec3"],["M018","backend/routers/agenda_resources.py",2571,54,"896116e7059d6b3997c08a754887015641b6540fb9a0591ebfa17428e2b8ecc2"],["M019","backend/routers/agenda_settings.py",17861,489,"a9cb4b2201f50aa9479eceefe173c10caa628fdbdcba5b2dee6e067af366059c"],["M020","backend/routers/ai_feedback.py",13211,352,"9057ca7737c0e4157047a940eb23d3c715345ccb16e3486a7cec2c9369ee904a"],["M021","backend/routers/analytics.py",4410,117,"c350fe2ac5f5b23c0d15f39cd727a6e226ca721bc2b261cf36056cf248ed3de8"],["M022","backend/routers/appointments.py",31619,751,"358e991bcc791663044399f03538276d67c496b0ae1c0328f0893edc80d40d9b"],["M023","backend/routers/auth.py",27496,730,"94a6bd1cdfa9e9020743c2203a61d7a403854c2e2e343a59e585a68c2eb63c05"],["M024","backend/routers/bot_cb03_confirm_g2.py",19668,433,"742317955473496783f577e4d62374855ccb4294783cd9f5ba09ab0767bd869d"],["M025","backend/routers/bot_cb03_safe_actions.py",11305,262,"eb8692615103207e56bbc6dda1d1210db30ff6ee0228f56506964ff04bfdc1ae"],["M026","backend/routers/bot_cb03_status_prepare.py",6391,155,"8213377fdfdc53547427bfb87f24cfd00c56ad32f9a1467cbe4d50f7ecbd71d8"],["M027","backend/routers/bot_guided_nlu_cb02.py",7664,191,"f12be720c93829e36c85ad2ef8c60cc234b66d0b3ec2dbcb5cc2833f862b59d4"],["M028","backend/routers/bot.py",21832,528,"a83454a25110802cf062b4213eda526386c69c484162ea185b82a128de797d72"],["M029","backend/routers/catalog.py",5504,157,"1e96bb2c3bad4dd1257f1f841853015731141b834921f038b3aaff300958c6a4"],["M030","backend/routers/clinical_data.py",7720,173,"0fcaaf9ebd047149656a1f5beae933bbb4e5cc82a8a0946b30ee292268f73c01"],["M031","backend/routers/clinics.py",14166,384,"097b7b4501aa06419df1a8e3117cffcb6e7053f5a26bc021722389d79c1cac4d"],["M032","backend/routers/documents.py",58681,1237,"485d86ff17a6d355716486e8d86023f636c4790b72e4882a7d5b9252c18365e9"],["M033","backend/routers/frontdesk.py",13002,319,"bd8dbba325afa4b28026226756e80016ac5230c4dacd776c841f628c75c66068"],["M034","backend/routers/ia.py",25646,525,"b01fb469940d89b57245205498fbaf99fb069fd9c3cb0f696c7aec4e53c25dc2"],["M035","backend/routers/imaging_acquisition_b06.py",7084,153,"79b0a832e46c1e793628834abc65faa30b08a0e50059cf909c4429b74dd08f7b"],["M036","backend/routers/imaging_acquisition_review_rebuild.py",5482,109,"ce13d666aa08bc8409bf7f812fc1ebdfc04bde740deb9f8c76802f5e7f1b2c4a"],["M037","backend/routers/installments.py",10863,280,"67c62499fa8a36b8c159f681642e5e8caf909802f585bea5d738b6ba6f2dc4ba"],["M038","backend/routers/intelligence.py",23981,606,"efbcd14e189f4789ee680f289f0f94124db72c7f26fa3cc4ed5e02ef68b1e20f"],["M039","backend/routers/lab_jobs.py",7293,210,"50ee1ebaa3093d8cfeee4fc9b5250500c994d034fc2f5e9ff41048909cb25f42"],["M040","backend/routers/legacy_migration_v15.py",6065,142,"3a3fe5a413d98e23a6c086a9b34df118aa67023818e00be6284da6e03a563b3a"],["M041","backend/routers/medications.py",2501,71,"e7b1df0d43ed012e0bdf8c96cd6a9d7ab8cc4378b887f3675c3c1af0ad68dacf"],["M042","backend/routers/mobile_passkey.py",22011,499,"081f95890e3210c96922e43a7d6722d6e37f349e0a6be27f528781bc4d7947e7"],["M043","backend/routers/mobile_push.py",7975,199,"b6982b34647e078e8681367955d4e6870acb334fd01417665f64e2ed2fcdcfd8"],["M044","backend/routers/mobile.py",34421,822,"bd38c28c99f39fd893cc15b67cad320118b7d364c99c26fb65bf364f3ebb01be"],["M045","backend/routers/motifs.py",5149,159,"ca463b805192d519af7909c0f2562f3c9cb4028b39aba9278cc855bc9906d733"],["M046","backend/routers/ortho_presenter_sandbox.py",6274,155,"d2561c0ea468e51e22a3f906b238681fb97b1d2cb8acc261af451a66c16eaf20"],["M047","backend/routers/partner_catalog.py",14853,411,"f8de11e141f4ceff6214f1b2bae56f7cdbd0df90fa7cb7976e1373fd523642c4"],["M048","backend/routers/partner_orders.py",23545,634,"f6d40017790883f4005fada51a1456751aa923d62f671d3b0eab1d482aba0f28"],["M049","backend/routers/partner_sync_safety.py",2286,54,"d9186ac20ed49ff4cb30a0aee2c1880699df63134d7d16684947847ee71f8adb"],["M050","backend/routers/patient_companion.py",1248,17,"f70a2b38687aeab66fa27b8e6b2c242b7a909f0a95f26e7d20f5d942d8cecd1e"],["M051","backend/routers/patients.py",72030,1803,"2207370b7de7086526c4f0d2a34f56699c9539922a80e72a67f22b87278804a5"],["M052","backend/routers/prescriptions.py",16228,385,"ddad2296e5fc37d1cbdaba4a1c2d76fa41bdaa6e92485ec0946cce93a8bce8ce"],["M053","backend/routers/public.py",9971,250,"585f57cc8c65f36d2d7fb74b3a45418a3178a2c351bdda3ae79f71b1461c35b6"],["M054","backend/routers/r5_preferences.py",12754,256,"5f156a9d4aa774312947fd3d5413adc4a78899596c2e022c64fbd93993d601ef"],["M055","backend/routers/station_patient_session.py",44852,1085,"ee2362f98c33ed95b95dd7c4d1550e1b9dad4f8e5e450fa5cfa692f871105ee3"],["M056","backend/routers/station_print_config_admin.py",10065,270,"750d7e5024105ce9e6ca6d9f70ba0f0405060cb8c16a70d21b472be31b7b4c45"],["M057","backend/routers/stats.py",6733,165,"47783dfdde24fe0e0c95e73553d4e0a974c49146339b77f4023efd1ff4598db0"],["M058","backend/routers/stock.py",4707,146,"009a98bb51d6de32d9c0e036c97b91e28c216f97538df0adbddc74993875503c"],["M059","backend/routers/superadmin.py",15383,398,"7d46eb2275d295cec30e320a54a522e398a6b270acaed411a006dc91749260e7"],["M060","backend/routers/team.py",17970,442,"002c041e3657924acd75dab317c452b6b15f5a16f440fe867210612967f33337"],["M061","backend/routers/templates.py",5167,82,"b798f387d3f2e2f0feb59bd54f9ca1fc862c8f8156d8f57158f8c4aedbc64c70"],["M062","backend/routers/verification.py",16949,405,"9841c55dee516bea4540b62461b85fba145d47252244a5a9e927d23eda2ef5b8"],["M063","backend/routers/workstation_mode.py",42464,1224,"d09f24fac6b8a1576e70d6d243e07709e66cfa2427d77ed12bd7e0b524961229"],["M064","backend/schemas/__init__.py",10012,339,"a24ae380100593a072b5dea41f258e40093a482c54a3e5a04fb582f34cca66cf"],["M065","backend/services/archive_service.py",42741,905,"bd3d99f57c381d9ae97d8667b90e93275ecca6c998098c017a4835c49b44d190"],["M066","backend/services/audit_service.py",1919,59,"b9e531b2d1f87d947d78a1a3ecb871567b58f60265d753845004dacdecd89834"],["M067","backend/services/base_template_core.py",35646,742,"0124e27e2cb1aae58c485c22f1ff832d47133246c20d90b34e097eadd563aa54"],["M068","backend/services/bilan_ortho_engine.py",4537,102,"78fe2199e38d6b4737663729d686b45514fb4c07b674fbcc1ecea17ec7be1f93"],["M069","backend/services/cephalo_safe_engine.py",2675,69,"5df8242cbac7780cd0222176a8f3bb96b9f396e9b0eb348b200dd4f93a3de12b"],["M070","backend/services/cephalo_service.py",11050,274,"23765bea18f0226a0201286483c9632aa8528fe47f58740481b76765ee86282b"],["M071","backend/services/clinical_coherence.py",5094,150,"c11670c17a61667ced26251d8457d0ae23a80b0d8e32874ab758f556923104ab"],["M072","backend/services/document_factory.py",12039,223,"fc9094e2b005a93919217c04236b332296dce70a07d9f31565d7bc59d12f66c5"],["M073","backend/services/generators/bilan_ortho_gen.py",19684,368,"eb6227dd5f0294e3436087d6fad87af535666baeccfaee24e1f5d54b8af5ed63"],["M074","backend/services/generators/ordonnance_gen.py",17575,381,"2fceb748a6599213aa7dcdeb4eec3e841428dc4257c309381442f862f1fac5ab"],["M075","backend/services/license_service.py",9886,224,"ab893b19bfdc3ef4f5e2f002be55ebd00ea0ca7fb950412d341ec281b8bbd207"],["M076","backend/services/mobile_biometric.py",14489,323,"493f45f37467e3b25c02aa1360c8d34bbe5ecae769ddecf3bfb0d0dc45802a04"],["M077","backend/services/panoramic_service.py",12129,256,"02bd196db39896f7fbfd7cb95ea6bc06e42eabee68f7dd86df296f3ca8792362"],["M078","backend/services/prescription_service.py",12961,300,"887049d22a68e82100fb91c1cd2301ae8fba4416d89104fe9979f1578761745b"],["M079","backend/services/signup_email_otp_rehearsal.py",14469,294,"c2b6dbacdeddf7177b6de10ecd3981a1b369d2ece6b609ab54984c6d0f66a082"],["M080","backend/services/sota_panoramic_service.py",9163,217,"6273ffaa5e0a0477c71f27420571e52d3cc5abb33c7bb6a57a8c609dd58e161c"],["M081","backend/services/sota_vision_service.py",4506,126,"3c242b61c53522d6656e507c41abc3ec2294e44e419d7e9a7bea4ddce3440a4c"],["M082","backend/services/srpose38_pipeline.py",7912,198,"c692a764fd6f359631516c0b3fa8503769482efc69a1cea92fafd4f4e9138554"],["M083","backend/services/sync_manager.py",2634,72,"0e7b4b6746396b5773ac365897dde92fc69e6b73764094a15fb0c300f07823be"],["M084","backend/services/vision_service.py",6504,173,"1dcb555ab52abeb92a1ba6be21fc47133d94bfecfa3d21623bb12c7bb6b36a8c"],["M085","backend/utils/access_control.py",1295,29,"f7cc30e53193515f310681fa33f37b09d17fb73a20e54bc8443955b18f16ff4c"]]
STATIC_RUNTIME_CATEGORIES = {"Unsafe MEDIA_ROOT for rehearsal":"PRODUCT_MEDIA_ROOT","SQLite foreign key enforcement unavailable":"PRODUCT_SQLITE_FK","invalid isolated OTP configuration":"PRODUCT_OTP_CONFIG","OTP rehearsal disabled":"PRODUCT_OTP_DISABLED","RESTORE_PROVENANCE_AMBIGUOUS_SQLITE_URI":"PRODUCT_RESTORE_AMBIGUOUS","RESTORE_PROVENANCE_PATH_UNVERIFIED":"PRODUCT_RESTORE_PATH"}


def diagnostic_origin(error):
    chosen = ("UNKNOWN", 0)
    trace = error.__traceback__
    while trace is not None:
        # Diagnostic only: failure to validate a source is not an acceptance change.
        try:
            raw_path = Path(trace.tb_frame.f_code.co_filename)
            for token, relative, size, max_line, digest in FRAME_ALLOWLIST:
                path = ROOT/relative
                if raw_path != path or not (1 <= trace.tb_lineno <= max_line):
                    continue
                if not ordinary_file(path) or path.stat().st_size not in (size, size+max_line):
                    continue
                with path.open("rb") as stream:
                    raw = stream.read(size+max_line+1)
                if len(raw) != path.stat().st_size:
                    continue
                if hashlib.sha256(raw).hexdigest() != digest:
                    canonical=raw.replace(b"\r\n",b"\n")
                    if raw != canonical.replace(b"\n",b"\r\n") or len(canonical) != size or hashlib.sha256(canonical).hexdigest() != digest:
                        continue
                chosen = (token, trace.tb_lineno)
                break
        except (OSError, ValueError, TypeError):
            pass
        trace = trace.tb_next
    return chosen

def failure_kind(error):
    for kind, cls in (("MISSING_MODULE", ModuleNotFoundError), ("IMPORT", ImportError), ("PERMISSION", PermissionError), ("TIMEOUT", TimeoutError), ("SQLITE", sqlite3.DatabaseError), ("OS", OSError), ("VALUE", ValueError), ("TYPE", TypeError), ("ASSERTION", AssertionError), ("RUNTIME", RuntimeError)):
        if isinstance(error, cls):
            return kind
    return "OTHER"


def need(ok, label):
    if not ok:
        raise RuntimeError(label)


def ordinary_dir(path):
    return path.is_dir() and not path.is_symlink() and path.resolve(strict=True) == path and not (getattr(path.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def ordinary_file(path):
    return path.is_file() and not path.is_symlink() and path.resolve(strict=True) == path and stat.S_ISREG(path.stat().st_mode) and path.stat().st_nlink == 1 and not (getattr(path.stat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def verify_native(native):
    manifest = native/"manifest.json"
    digest = "644da1349c40e6328f91405c2cc501b0733613bda1fe9a0540eaeb95819d7018"
    need(ordinary_file(manifest) and manifest.stat().st_size == 21151, "BACKEND_NATIVE_MANIFEST")
    with manifest.open("rb") as stream:
        raw = stream.read(21152)
    need(len(raw) == 21151 and hashlib.sha256(raw).hexdigest() == digest, "BACKEND_NATIVE_MANIFEST_HASH")
    rows = json.loads(raw)["files"]
    need(len(rows) == 30 and len({row["path"] for row in rows}) == 30, "BACKEND_NATIVE_COUNT")
    expected = {manifest}
    for row in rows:
        path = native/row["path"]
        need(path.is_relative_to(native) and all(ordinary_dir(parent) for parent in path.parents if parent.is_relative_to(native)) and ordinary_file(path) and path.stat().st_size == row["bytes"], "BACKEND_NATIVE_MEMBER")
        with path.open("rb") as stream:
            content = stream.read(row["bytes"]+1)
        need(len(content) == row["bytes"] and hashlib.sha256(content).hexdigest() == row["sha256"], "BACKEND_NATIVE_MEMBER_HASH")
        expected.add(path)
    seen = set()
    for base, dirs, names in os.walk(native, followlinks=False):
        base = Path(base)
        need(ordinary_dir(base) and all(ordinary_dir(base/name) for name in dirs), "BACKEND_NATIVE_PARENT")
        for name in names:
            f = base/name
            need(ordinary_file(f), "BACKEND_NATIVE_FILE")
            seen.add(f)
    need(seen == expected, "BACKEND_NATIVE_EXACT_SET")


def no_weights():
    models = ROOT/"backend"/"ai_models"
    need(not os.path.lexists(models/"panoramic_model.onnx"), "BACKEND_PANORAMIC_WEIGHT_PRESENT")
    if os.path.lexists(models):
        need(ordinary_dir(models), "BACKEND_MODEL_DIR")
        suffixes = {".onnx", ".pt", ".pth", ".pkl", ".pickle", ".ckpt", ".safetensors", ".h5", ".tflite", ".bin", ".weights", ".pb", ".engine"}
        for base, dirs, files in os.walk(models, followlinks=False):
            base = Path(base)
            need(ordinary_dir(base) and all(ordinary_dir(base/name) for name in dirs), "BACKEND_MODEL_PARENT")
            need(all(ordinary_file(base/name) and (base/name).suffix.lower() not in suffixes for name in files), "BACKEND_MODEL_WEIGHT_PRESENT")



# Public donor lock: 6e88f5fc/qa/u3-ucrt-r4-font/font-assets.lock.json (SHA 16b9e5d2...)
FONT_LOCK = [["DejaVuSans-Bold.ttf",704128,"b184b89e3c1075f22f6b71575b6fc20d4972b3cfd3b23322ca6fd596dcaef167"],["DejaVuSans-BoldOblique.ttf",641720,"6edf0283160186af451cbee71e7b845f2e4cabf264bb992ce668c83c25465e6f"],["DejaVuSans-Oblique.ttf",633840,"ccdf74b350f11fd3dd5774de50e5e6346a1a5da1f5b7d5fb83590665e97a5213"],["DejaVuSans.ttf",756072,"3fdf69cabf06049ea70a00b5919340e2ce1e6d02b0cc3c4b44fb6801bd1e0d22"],["DejaVuSansMono-Bold.ttf",331536,"baada9a5172fe20886251aff0433fc38461912d5daf07287e7bee56620a8da96"],["DejaVuSansMono-BoldOblique.ttf",253116,"a69081c15c76c827e0a27a5a7f5c74b6135c843499955495ffa8c20d3a98288b"],["DejaVuSansMono-Oblique.ttf",251472,"28052813f7a709fc89f52d192dc995ef4f0fdc5c3d7b73a49d6849b1916d0cd0"],["DejaVuSansMono.ttf",340240,"602ec86b8948cfcd956482fe64f94c36c867770149ef2f791d4613f443bcecb3"],["DejaVuSerif-Bold.ttf",355692,"c3753f2ed6bc673f15846dc45addbeb3b9c872f32fb18fd53a21f1bef1ed7676"],["DejaVuSerif-BoldItalic.ttf",347064,"d93efec7a9d2e826768d1a2ee95b95870e15e29599a84f3484af1de1cec2e181"],["DejaVuSerif-Italic.ttf",345612,"3e7994fbc54fa10ce3352a42d548fadd7d9cadb69cb1109bc9d960f6dac57f04"],["DejaVuSerif.ttf",379740,"107244956e9962b9e96faccdc551825e0ae0898ae13737133e1b921a2fd35ffa"],["LICENSE_DEJAVU",4816,"d75938dec098f06f0ac3c00853065d94f020be1c3c62ef1dc2975ba15b4d9b0e"]]


def provision_latin_assets():
    from importlib.metadata import distribution
    site=Path(sys.prefix)/"Lib"/"site-packages"
    need(ordinary_dir(ROOT) and ordinary_dir(ROOT/"backend") and ordinary_dir(site), "BACKEND_FONT_ROOT")
    dist=distribution("matplotlib")
    need(dist.version=="3.10.8" and dist.files is not None, "BACKEND_FONT_DISTRIBUTION")
    expected_dir=site/"matplotlib"/"mpl-data"/"fonts"/"ttf"
    need(all(ordinary_dir(p) for p in expected_dir.parents if p.is_relative_to(site)) and ordinary_dir(expected_dir), "BACKEND_FONT_SOURCE")
    contents={}
    for name,size,digest in FONT_LOCK:
        relative="matplotlib/mpl-data/fonts/ttf/"+name
        matching=[f for f in dist.files if f.as_posix()==relative]
        need(len(matching)==1, "BACKEND_FONT_SOURCE")
        src=Path(dist.locate_file(matching[0]))
        need(src==expected_dir/name and ordinary_file(src) and src.stat().st_size==size, "BACKEND_FONT_SOURCE")
        before=src.stat()
        with src.open("rb") as stream:
            raw=stream.read(size+1)
        after=src.stat()
        need(ordinary_file(src) and before.st_size==after.st_size==size and before.st_mtime_ns==after.st_mtime_ns and len(raw)==size and hashlib.sha256(raw).hexdigest()==digest, "BACKEND_FONT_HASH")
        contents[name]=raw
    need(len(contents)==13 and sum(map(len,contents.values()))==5345048, "BACKEND_FONT_EXACT_SET")
    parent=ROOT/"backend"
    for component in ("static","assets","fonts"):
        parent=parent/component
        if not os.path.lexists(parent):
            parent.mkdir()
        need(ordinary_dir(parent), "BACKEND_FONT_DEST")
    dest=parent/"dc-latin-v1"
    need(not os.path.lexists(dest), "BACKEND_FONT_DEST")
    dest.mkdir()
    need(ordinary_dir(dest), "BACKEND_FONT_DEST")
    for name,size,digest in FONT_LOCK:
        path=dest/name
        with path.open("xb") as stream:
            stream.write(contents[name])
        need(ordinary_file(path) and path.stat().st_size==size, "BACKEND_FONT_DEST")
        with path.open("rb") as stream:
            actual=stream.read(size+1)
        need(len(actual)==size and hashlib.sha256(actual).hexdigest()==digest, "BACKEND_FONT_HASH")
    need(ordinary_dir(dest) and {p.name for p in dest.iterdir()}==set(contents), "BACKEND_FONT_EXACT_SET")
    print("DC_R13_LOCKED_LATIN_ASSETS_PASS files=13 bytes=5345048",flush=True)



# Windows CPython 3.12.10 audits list2cmdline(argv), not the original list.
# Recognize only this exact already-denied local version lookup; never execute it.
def is_expected_version_refusal(args, phase):
    if phase != "PRODUCT_IMPORT" or len(args) != 4:
        return False
    executable, argv, cwd, env = args
    if executable is not None or env is not None or cwd != str(ROOT/"backend"):
        return False
    if isinstance(argv, str):
        return argv == "git rev-parse --short HEAD"
    return isinstance(argv, (list, tuple)) and tuple(argv) == ("git","rev-parse","--short","HEAD")


# Provenance is checked against the exact retained offline wheel and installed source.
# Compile only; do not import the dependency before PRODUCT_IMPORT.
def expected_ipv6_probe(runner):
    import io
    import zipfile
    import types
    import base64
    from importlib.metadata import distribution
    member = "urllib3/util/connection.py"
    filename = "urllib3-2.6.3-py3-none-any.whl"
    wheel_digest = "bf272323e553dfb2e87d9bfd225ca7b0f467b919d7bbd355436d3fd37cb0acd4"
    source_digest = "2633bbdb69731e5ccb5cf4e4afd65605d86c7979cc5633126f50c92d5ad74a74"
    prefix = Path(sys.prefix)
    work = prefix.parent.parent
    wheel_dir = work/"wheels"
    wheel = wheel_dir/filename
    need(prefix.name=="env" and prefix.parent.name=="runtime" and work.parent==runner and all(ordinary_dir(p) for p in (work,prefix.parent,prefix,wheel_dir)), "BACKEND_IPV6_PROBE_PROVENANCE")
    need(ordinary_file(wheel) and wheel.stat().st_size==131584, "BACKEND_IPV6_PROBE_PROVENANCE")
    with wheel.open("rb") as stream:
        raw=stream.read(131585)
    need(len(raw)==131584 and hashlib.sha256(raw).hexdigest()==wheel_digest, "BACKEND_IPV6_PROBE_PROVENANCE")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries=[v for v in archive.infolist() if v.filename==member]
        need(len(entries)==1 and not entries[0].is_dir() and entries[0].file_size==4444, "BACKEND_IPV6_PROBE_PROVENANCE")
        with archive.open(entries[0]) as stream:
            source=stream.read(4445)
    need(len(source)==4444 and source.count(b"\n")==137 and b"\r" not in source and hashlib.sha256(source).hexdigest()==source_digest, "BACKEND_IPV6_PROBE_PROVENANCE")
    dist=distribution("urllib3")
    files=[v for v in (dist.files or ()) if str(v)==member]
    expected_record=base64.urlsafe_b64encode(bytes.fromhex(source_digest)).decode("ascii").rstrip("=")
    need(dist.version=="2.6.3" and len(files)==1 and files[0].size==4444 and files[0].hash is not None and files[0].hash.mode=="sha256" and files[0].hash.value==expected_record, "BACKEND_IPV6_PROBE_PROVENANCE")
    p=prefix/"Lib"/"site-packages"/"urllib3"/"util"/"connection.py"
    need(Path(dist.locate_file(files[0]))==p and all(ordinary_dir(v) for v in (p.parent,p.parent.parent,p.parent.parent.parent,prefix/"Lib")) and ordinary_file(p) and p.stat().st_size==4444, "BACKEND_IPV6_PROBE_PROVENANCE")
    with p.open("rb") as stream:
        installed=stream.read(4445)
    need(installed==source and "urllib3" not in sys.modules and "urllib3.util.connection" not in sys.modules, "BACKEND_IPV6_PROBE_PROVENANCE")
    top=compile(source,str(p),"exec",dont_inherit=True,optimize=sys.flags.optimize)
    nested=[v for v in top.co_consts if type(v) is types.CodeType and v.co_name=="_has_ipv6" and v.co_firstlineno==114]
    need(len(nested)==1, "BACKEND_IPV6_PROBE_PROVENANCE")
    return (str(p),top,nested[0])


def is_expected_ipv6_refusal(args, phase, frame, expected):
    # Classification only; the caller still raises the original refusal.
    try:
        from importlib.machinery import SourceFileLoader
        if phase!="PRODUCT_IMPORT" or len(args)!=2 or type(args[1]) is not tuple or args[1]!=("::1",0):
            return False
        sock=args[0]
        if type(sock) is not socket.socket or sock.family!=socket.AF_INET6 or sock.type!=socket.SOCK_STREAM or sock.proto!=0:
            return False
        path,top,code=expected
        if frame is None or frame.f_lineno!=127 or frame.f_code!=code or frame.f_code.co_filename!=path or frame.f_locals.get("host")!="::1" or frame.f_locals.get("sock") is not sock:
            return False
        module=sys.modules.get("urllib3.util.connection")
        if module is None or module.__dict__ is not frame.f_globals or module.__file__!=path:
            return False
        spec=module.__spec__
        if spec is None or spec.name!="urllib3.util.connection" or spec.origin!=path or spec._initializing is not True or type(spec.loader) is not SourceFileLoader or spec.loader.path!=path:
            return False
        fn=module.__dict__.get("_has_ipv6")
        if fn is None or fn.__code__ is not frame.f_code or fn.__globals__ is not frame.f_globals:
            return False
        caller=frame.f_back
        return caller is not None and caller.f_globals is frame.f_globals and caller.f_lineno==137 and caller.f_code==top and caller.f_code.co_filename==path
    except Exception:
        return False


def main():
    stage("HOST")
    need(os.name == "nt" and sys.version_info[:3] == (3, 12, 10), "BACKEND_TARGET")
    need(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "BACKEND_RUNNER")
    need(os.environ.get("GITHUB_REPOSITORY_ID") == "1468617084" and os.environ.get("GITHUB_REPOSITORY_OWNER_ID") == "262976758", "BACKEND_REPO")
    need(os.environ.get("GITHUB_REF") == "refs/heads/main" and os.environ.get("GITHUB_SHA") == os.environ.get("DC_EXPECTED_SHA"), "BACKEND_HEAD")
    need(len(sys.argv) == 3, "BACKEND_ARGS")
    stage("RAW_PATHS")
    runner = Path(os.environ["RUNNER_TEMP"])
    native = Path(sys.argv[1])
    lab = Path(sys.argv[2])
    need(all(p.is_absolute() for p in (runner, native, lab)) and ordinary_dir(native.parent), "BACKEND_RAW_PATHS")
    need(ordinary_dir(runner) and ordinary_dir(native) and ordinary_dir(lab) and native.parent == lab.parent and native.parent.parent == runner and Path(sys.prefix).resolve().is_relative_to(runner), "BACKEND_ISOLATION")
    stage("NATIVE_MANIFEST")
    verify_native(native)
    stage("MODEL_WEIGHTS")
    no_weights()
    stage("LOCAL_CONFIG")
    need(not any(lab.iterdir()) and not any(os.path.lexists(ROOT / "backend" / x) for x in (".env", ".env.local", "firebase_creds.json", "core/firebase_creds.json")), "BACKEND_LOCAL_CONFIG_REFUSED")
    stage("EPHEMERAL_ENV")
    for name in ("data", "config", "logs", "runtime", "roaming", "local", "home", "tmp", "media-rehearsal"):
        (lab / name).mkdir()
    need(ordinary_dir(lab/"media-rehearsal"), "BACKEND_ISOLATION")
    db = lab / "fresh-rehearsal.db"
    envfile = lab / "runtime.env"
    envfile.write_text("", encoding="utf-8")
    os.environ.update({
        "APPDATA": str(lab/"roaming"), "LOCALAPPDATA": str(lab/"local"), "USERPROFILE": str(lab/"home"),
        "TEMP": str(lab/"tmp"), "TMP": str(lab/"tmp"), "HOME": str(lab/"home"),
        "DIGITALCROWN_USER_DATA_DIR": str(lab/"data"), "DIGITALCROWN_CONFIG_DIR": str(lab/"config"),
        "DIGITALCROWN_LOG_DIR": str(lab/"logs"), "DIGITALCROWN_RUNTIME_DIR": str(lab/"runtime"),
        "DIGITALCROWN_ENV_FILE": str(envfile), "ENVIRONMENT": "e2e_install_rehearsal",
        "MEDIA_ROOT": str(lab/"media-rehearsal"),
        "DATABASE_URL": f"sqlite:///{db.as_posix()}", "SECRET_KEY": secrets.token_hex(32),
        "CABINET_MASTER_KEY_HEX": secrets.token_hex(32), "DIGITALCROWN_ISOLATED_RUNTIME": "1",
        "DIGITALCROWN_INSTANCE_ID": "r13-empty-rehearsal", "TELEMETRY_ENABLED": "false",
        "SUPERADMIN_EMAIL": "", "PATIENT_COMPANION_RELAY_URL": "", "PATIENT_COMPANION_RELAY_BOOTSTRAP_SECRET": "",
        "GOOGLE_CLIENT_ID": "", "GOOGLE_CLIENT_SECRET": "", "SMTP_HOST": "", "SENTRY_DSN": "",
        "MAGIC": str(native/"share"/"misc"/"magic.mgc"),
    })
    need(not db.exists(), "BACKEND_DB_NOT_FRESH")
    stage("FONT_ASSETS")
    provision_latin_assets()
    stage("DLL_DIR")
    dll = os.add_dll_directory(str(native/"bin"))
    os.environ["PATH"] = str(native/"bin")+os.pathsep+os.environ["PATH"]
    sys.path.insert(0, str(ROOT))
    expected_probe=expected_ipv6_probe(runner)
    blocked = []
    expected_ipv6_refusals = []
    # Finite diagnostic counters only; every denial below is unchanged.
    denied_counts = {}
    denied_codes = {"socket.bind":"E01","socket.connect":"E02","socket.getaddrinfo":"E03","socket.gethostbyname":"E04","socket.gethostbyaddr":"E05","socket.getnameinfo":"E06","socket.sendto":"E07","os.system":"E08","os.startfile":"E09","subprocess.Popen":"E10"}
    expected_version_refusals = []
    port = 0
    own_listener = None
    def audit(event, args):
        if event == "socket.bind":
            allowed = STAGE=="UVICORN_LIFESPAN" and own_listener is not None and len(args)==2 and args[0] is own_listener and args[1]==("127.0.0.1", 0)
        elif event == "socket.connect":
            allowed = len(args) == 2 and port != 0 and args[1] == ("127.0.0.1", port)
        elif event == "socket.getaddrinfo":
            allowed = len(args) >= 2 and args[0] == "127.0.0.1" and args[1] == port
        elif event in {"socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo", "socket.sendto", "os.system", "os.startfile"}:
            allowed = False
        elif event == "subprocess.Popen":
            # Product version lookup may be refused; never execute a child.
            if is_expected_version_refusal(args, STAGE):
                expected_version_refusals.append(1)
                raise PermissionError("BACKEND_VERSION_LOOKUP_BLOCKED")
            allowed = False
        else:
            return
        if not allowed:
            if event=="socket.bind":
                try:
                    origin=sys._getframe(1)
                except Exception:
                    origin=None
                if is_expected_ipv6_refusal(args,STAGE,origin,expected_probe):
                    expected_ipv6_refusals.append(1)
                    raise PermissionError("BACKEND_EGRESS_OR_PROCESS_REFUSED")
            blocked.append(event)
            key = (STAGE if STAGE in STAGES else "UNKNOWN", denied_codes.get(event, "UNKNOWN"))
            denied_counts[key] = min(9999, denied_counts.get(key, 0) + 1)
            raise PermissionError("BACKEND_EGRESS_OR_PROCESS_REFUSED")
    # Create the event loop before audit: Windows asyncio internally creates its local wakeup socket pair.
    stage("EVENT_LOOP")
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    # Audit policy applies before any product import. Native modules are not an OS-level sandbox.
    stage("AUDIT")
    sys.addaudithook(audit)
    stage("RUNTIME_SAFETY_IMPORT")
    from backend.core.runtime_safety import database_target_fingerprint, assert_runtime_startup_allowed, REHEARSAL_MIGRATION_ONLY
    os.environ["DIGITALCROWN_ISOLATION_DB_FINGERPRINT"] = database_target_fingerprint(os.environ["DATABASE_URL"])
    stage("POLICY_CONFIG")
    from backend.config import settings
    need(settings.ENVIRONMENT == "e2e_install_rehearsal" and settings.DATABASE_URL == os.environ["DATABASE_URL"] and assert_runtime_startup_allowed(settings) == REHEARSAL_MIGRATION_ONLY, "BACKEND_POLICY")
    stage("PRODUCT_IMPORT")
    from backend.main import app
    stage("ORM_AND_SQLCIPHER_IMPORT")
    from backend import models, database
    from backend.core.operator_baseline_metadata import register_operator_baseline_metadata
    from backend.core.sqlite_alembic_baseline import bootstrap_empty_sqlite_to_head
    from backend.core.schema_runtime import CURRENT_ALEMBIC_HEAD, assert_database_at_current_head
    from sqlalchemy import inspect, text
    import uvicorn
    need(database.engine.dialect.driver == "pysqlcipher" and CURRENT_ALEMBIC_HEAD == "neo000000033", "BACKEND_DRIVER_HEAD")
    stage("BASELINE")
    register_operator_baseline_metadata(models.Base.metadata)
    with database.engine.begin() as conn:
        need(bool(conn.execute(text("PRAGMA cipher_version")).scalar()), "BACKEND_CIPHER")
        need(bootstrap_empty_sqlite_to_head(conn, models.Base.metadata, [CURRENT_ALEMBIC_HEAD]), "BACKEND_BASELINE")
    def empty_check():
        assert_database_at_current_head(database.engine)
        with database.engine.connect() as conn:
            tables = set(inspect(conn).get_table_names())
            need(set(models.Base.metadata.tables) <= tables, "BACKEND_TABLES")
            for table in ("users", "patients"):
                need(conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0, "BACKEND_NOT_EMPTY")
        return len(tables)
    stage("EMPTY_DB")
    before = empty_check()
    async def actual_startup():
        nonlocal port, own_listener
        stage("UVICORN_LIFESPAN")
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, lifespan="on", access_log=False, log_level="warning", timeout_graceful_shutdown=5, proxy_headers=False))
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            own_listener=listener
            try:
                listener.bind(("127.0.0.1", 0))
            finally:
                own_listener=None
            port = listener.getsockname()[1]
            listener.listen(8)
            listener.setblocking(False)
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async def ready():
                    while not server.started:
                        need(not task.done(), "BACKEND_STARTUP_FAILED")
                        await asyncio.sleep(0.05)
                await asyncio.wait_for(ready(), 60)
                stage("HTTP_HEALTH")
                reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 5)
                try:
                    writer.write(b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n")
                    await writer.drain()
                    async def response():
                        chunks = bytearray()
                        while True:
                            part = await reader.read(8193-len(chunks))
                            if not part:
                                return bytes(chunks)
                            chunks.extend(part)
                            need(len(chunks) <= 8192, "BACKEND_HEALTH_CAP")
                    raw = await asyncio.wait_for(response(), 10)
                    header, sep, body = raw.partition(b"\r\n\r\n")
                    need(sep and header.startswith(b"HTTP/1.1 200 "), "BACKEND_HEALTH_HTTP")
                    need(json.loads(body) == {"status":"ok","db":"ok","instance_id":"r13-empty-rehearsal"}, "BACKEND_HEALTH_JSON")
                finally:
                    writer.close()
                    await writer.wait_closed()
            finally:
                server.should_exit = True
                await asyncio.wait_for(task, 15)
            stage("SERVER_SHUTDOWN")
            need(not server.started or task.done(), "BACKEND_SHUTDOWN")
    try:
        loop.run_until_complete(actual_startup())
    finally:
        loop.close()
    stage("POSTCHECK")
    if len(expected_version_refusals)==1:
        print("DC_R13_EXPECTED_VERSION_PROBE_DENIED count=1",flush=True)
    need(empty_check() == before, "BACKEND_POSTCHECK_TABLES")
    if blocked:
        for (phase, code), count in sorted(denied_counts.items()):
            print(f"DC_R13_DENIED_EVENT stage={phase} event={code} count={count}",flush=True)
    need(not blocked, "BACKEND_POSTCHECK_AUDIT")
    need(len(expected_version_refusals)==1, "BACKEND_POSTCHECK_VERSION_REFUSAL")
    need(len(expected_ipv6_refusals)==1, "BACKEND_POSTCHECK_IPV6_REFUSAL")
    print("DC_R13_EXPECTED_IPV6_PROBE_DENIED count=1",flush=True)
    database.engine.dispose()
    need(ordinary_file(db) and db.stat().st_size > 0, "BACKEND_DB_FILE")
    stage("SQLITE_OPEN")
    plain = sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)
    try:
        try:
            stage("SQLITE_QUERY")
            plain.execute("SELECT name FROM sqlite_master").fetchall()
        except sqlite3.DatabaseError as error:
            need(getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_NOTADB, "BACKEND_PLAINTEXT_UNEXPECTED_ERROR")
        else:
            raise RuntimeError("BACKEND_PLAINTEXT_READABLE")
    finally:
        plain.close()
    stage("DONE")
    dll.close()
    print(f"DC_R13_CURRENT_SOURCE_BACKEND_HEALTH_PASS tables={before} revision={CURRENT_ALEMBIC_HEAD} users=0 patients=0 setup=false clinical=false", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        message = str(error) if type(error) is RuntimeError else ""
        label = message if message in GUARD_LABELS else STATIC_RUNTIME_CATEGORIES.get(message, "NONE")
        origin,line = diagnostic_origin(error)
        print(f"DC_R13_BACKEND_FAILURE stage={STAGE} kind={failure_kind(error)} label={label} origin={origin} line={line}", flush=True)
        raise SystemExit(1)
