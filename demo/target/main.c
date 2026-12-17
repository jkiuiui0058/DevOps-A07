#include <stdio.h>
#include "sensor.h"
#include "policy.h"

int main(void) {
    printf("%d\n", sensor_reading() + POLICY_CORRECTION);
    return 0;
}
