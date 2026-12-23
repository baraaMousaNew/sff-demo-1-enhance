# drivers

Put the InterSystems IRIS JDBC driver here: `intersystems-jdbc-<version>.jar`. If there is more than one, the newest
name wins. The Database tab and the DB steps of test runs pick it up from this folder, and `main.spec` copies the folder
into the dist build. To use a JAR somewhere else, set `IRIS_JDBC_JAR` to its full path, or pick it on the Database
tab. Java (JRE or JDK) must be installed on the machine.
