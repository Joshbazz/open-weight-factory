# model.sh: sourced by every pod script that needs to know the model. It reads the model's facts for this session's
# engine, MODEL_<FACT>, from the file the laptop wrote beside the kit (harness/models/<name>.json, through
# openfactory/adapters/outbound/models_folder.py). No script on the pod names a model: a new model is a new file on
# the laptop. Without the file a script stops here, with one line that says so.
KIT=${KIT:-/root/kit}
LAB_MODEL_FILE=${LAB_MODEL_FILE:-$KIT/model.env}
if [ ! -f "$LAB_MODEL_FILE" ]; then
  echo "!! no model file at $LAB_MODEL_FILE: the pod names no model of its own; \`prepare-pod\` writes it from the harness version's LAB_MODEL"
  exit 1
fi
# shellcheck disable=SC1090
. "$LAB_MODEL_FILE"
