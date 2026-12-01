package com.nexaflow.worker.labs;

import java.util.Map;

/** Measures SSTI-05 export times: java -cp worker.jar:worker-tests.jar com.nexaflow.worker.labs.Calibrate "<payload>" ... */
public final class Calibrate {
    private Calibrate() {}

    public static void main(String[] args) throws Exception {
        System.setProperty("org.freemarker.loggerLibrary", "none");
        DocumentExport lab = new DocumentExport();
        lab.warmUp();
        Map<String, Object> legit = DocumentExportTest.params(DocumentExportTest.LETTER);
        for (int i = 0; i < 5; i++) {
            lab.execute(DocumentExport.OPERATION, Lab.VULNERABLE, legit);
        }
        System.out.printf("baseline vulnerable: %d ms%n", time(lab, Lab.VULNERABLE, legit));
        System.out.printf("baseline secure:     %d ms%n", time(lab, Lab.SECURE, legit));
        for (String payload : args) {
            Map<String, Object> p = DocumentExportTest.params(DocumentExportTest.LETTER + "\n" + payload);
            System.out.printf("vulnerable %-70s %d ms%n", payload, time(lab, Lab.VULNERABLE, p));
            System.out.printf("secure     %-70s %d ms%n", payload, time(lab, Lab.SECURE, p));
        }
    }

    static long time(DocumentExport lab, String mode, Map<String, Object> p) throws LabError {
        long t = System.nanoTime();
        lab.execute(DocumentExport.OPERATION, mode, p);
        return (System.nanoTime() - t) / 1_000_000;
    }
}
