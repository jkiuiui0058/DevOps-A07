#include "sensor.h"

int sensor_reading(void) {
    return RAW_READING + SENSOR_OFFSET;
}
