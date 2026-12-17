"""Run with python3 -m unittest discover -s lab/labs/e8e10."""
import tempfile
import unittest
from pathlib import Path
from lab import compilation_rules


class VerificationRecipeTest(unittest.TestCase):
    def test_course_recipe_and_rejection(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            (p/'main.c').write_text('int main(void){return 0;}\n')
            base = ('CC = gcc\nCFLAGS = -O0\napp: main.o\n'
                    '\t$(CC) main.o -o app\nmain.o: main.c\n'
                    '\t$(CC) $(CFLAGS) -c main.c -o main.o\nverify: app\n')
            recipe = '\ttest "$$(./app)" = "$$(cat expected.txt)"\n'
            (p/'Makefile').write_text(base+recipe)
            # Neither app nor expected.txt exists: analysis must not run verification.
            self.assertEqual(compilation_rules(p),
                             ({'main.o': ['main.c']}, {'main.o': ['main.c', ['-O0']]}))
            for unsafe in [recipe.replace('cat expected.txt', 'touch sentinel'),
                           recipe.rstrip()+'; touch sentinel\n',
                           '\t+touch sentinel\n',
                           '\t$(shell touch sentinel)\n',
                           '\t$(MAKE) verify\n']:
                (p/'Makefile').write_text(base+unsafe)
                with self.assertRaises(ValueError):
                    compilation_rules(p)
                self.assertFalse((p/'sentinel').exists())


if __name__ == '__main__':
    unittest.main()
