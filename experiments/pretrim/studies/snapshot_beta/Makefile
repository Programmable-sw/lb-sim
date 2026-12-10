# Build the Direct RDMA backend using the shared 64-NIC model preparation.
PRETRIM := ../..
ADAPTER := $(PRETRIM)/astra_rdma
SIM := $(PRETRIM)/../../sim
BUILD := $(PRETRIM)/.build/snapshot_beta
MODEL := $(BUILD)/model
BIN := $(BUILD)/simulate
SOURCES := $(shell find $(PRETRIM)/src -type f \( -name '*.cpp' -o -name '*.h' -o -name '*.inc' \))

.PHONY: all library
all: library
	$(MAKE) $(BIN)

library:
	$(MAKE) -C $(SIM) libhtsim.a

$(MODEL)/main.cpp: $(SOURCES) $(ADAPTER)/prepare_model.py
	python3 $(ADAPTER)/prepare_model.py $(PRETRIM)/src $(MODEL)

$(BIN): simulate.cpp linear_schedule.h pair_keys.h study_workloads.h $(MODEL)/main.cpp $(ADAPTER)/backend.cpp $(ADAPTER)/backend.h $(ADAPTER)/model_hooks.inc $(ADAPTER)/direct_schedule.h $(SIM)/libhtsim.a
	$(CXX) -std=c++17 -O2 -I$(BUILD) -I$(ADAPTER) -I$(SIM) simulate.cpp $(ADAPTER)/backend.cpp $(SIM)/libhtsim.a -o $@

.PHONY: ndp
ndp: library
	$(MAKE) $(BUILD)/ndp

$(BUILD)/ndp: ndp.cpp study_workloads.h pair_keys.h $(ADAPTER)/direct_schedule.h $(PRETRIM)/src/network_timing.h $(PRETRIM)/src/ops_random_entropy.h $(PRETRIM)/src/pooled_event.h $(SIM)/ndp.cpp $(SIM)/ndp.h $(SIM)/libhtsim.a
	mkdir -p $(BUILD)
	$(CXX) -std=c++17 -O2 -DRESEND_ON_TIMEOUT -I$(PRETRIM)/src -I$(ADAPTER) -I$(SIM) ndp.cpp $(SIM)/ndp.cpp $(SIM)/libhtsim.a -o $@
