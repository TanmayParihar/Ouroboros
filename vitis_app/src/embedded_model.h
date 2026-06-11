#ifndef EMBEDDED_MODEL_H
#define EMBEDDED_MODEL_H

#include "inference.h"

#define EMBEDDED_MODEL_OK          0
#define EMBEDDED_MODEL_ERR_MAGIC   1
#define EMBEDDED_MODEL_ERR_CONFIG  2
#define EMBEDDED_MODEL_ERR_SIZE    3

int embedded_model_load(model_t *m);
u32 embedded_model_total_bytes(void);

#endif /* EMBEDDED_MODEL_H */
