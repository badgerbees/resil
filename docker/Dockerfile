# Upstream Verilator image based on Ubuntu 24.04, with the C++ toolchain and FST dependencies.
FROM verilator/verilator:v5.048@sha256:342bf0e4468892f1abec354433c8332f177bc589f3553dbbd07b43fcec13eeb2

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        python3-dev python3-venv yosys z3 \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/resil-venv

# Match SBY to Ubuntu's Yosys 0.33 and use Ubuntu's Python packages for SBY.
RUN git clone --depth 1 --branch yosys-0.33 https://github.com/YosysHQ/sby.git /tmp/sby \
    && make -C /tmp/sby install PREFIX=/usr/local \
    && sed -i '1 s|^#!/usr/bin/env python3$|#!/usr/bin/python3|' /usr/local/bin/sby \
    && rm -rf /tmp/sby

ENV PATH="/opt/resil-venv/bin:${PATH}"

WORKDIR /workspace
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY --chmod=755 scripts/smoke_test.sh /usr/local/bin/resil-smoke-test
ENTRYPOINT []
CMD ["resil-smoke-test"]
