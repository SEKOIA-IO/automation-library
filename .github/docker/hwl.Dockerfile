# Image of the HWL actions of a module: the runner image plus the module manifest
# and its hwl directory, at their path in the module, which the Docker parameters
# of the actions name (e.g. hwl/actions/get_track.yml). Build context: the module
# directory.
ARG HWL_BASE_IMAGE
FROM ${HWL_BASE_IMAGE}
COPY --chown=nonroot:nonroot manifest.json /app/
COPY --chown=nonroot:nonroot hwl/ /app/hwl/
