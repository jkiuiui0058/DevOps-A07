CC = gcc
CFLAGS = -O0

.PHONY: clean verify
app: main.o helper.o
	$(CC) $(CFLAGS) main.o helper.o -o app

main.o: main.c sensor.h
	$(CC) $(CFLAGS) -c main.c -o main.o

helper.o: helper.c sensor.h
	$(CC) $(CFLAGS) -c helper.c -o helper.o

verify: app
	test "$$(./app)" = "$$(cat expected.txt)"

clean:
	rm -f app main.o helper.o
