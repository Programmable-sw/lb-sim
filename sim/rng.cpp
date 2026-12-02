#include <cstdlib>
#include <climits>
#include <random>
#include "rng.h"

using namespace std;

static mt19937 random_engine;
static mt19937 wred_random_engine;

void srand(unsigned seed)
{
    random_engine = mt19937(seed);
    wred_random_engine = mt19937(seed);
}

int rand()
{
    return random_engine() & INT_MAX;
}

void srandom(unsigned seed)
{
    srand(seed);
}

long random()
{
    return rand();
}

long wred_random()
{
    return wred_random_engine() & INT_MAX;
}
