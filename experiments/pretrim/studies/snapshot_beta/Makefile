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

$(BIN): simulate.cpp linear_schedule.h pair_keys.h $(MODEL)/main.cpp $(ADAPTER)/backend.cpp $(ADAPTER)/backend.h $(ADAPTER)/model_hooks.inc $(ADAPTER)/direct_schedule.h $(SIM)/libhtsim.a
	$(CXX) -std=c++17 -O2 -I$(BUILD) -I$(ADAPTER) -I$(SIM) simulate.cpp $(ADAPTER)/backend.cpp $(SIM)/libhtsim.a -o $@
