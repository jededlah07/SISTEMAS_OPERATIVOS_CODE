#include <iostream>

using namespace std;

double calcular_promedio(double notas[], int cantidad) {
    double suma = 0;
    for (int i = 0; i < cantidad; i++) {
        suma += notas[i];
    }
    return suma / cantidad;
}

void mostrar_resultado(double promedio) {
    cout << "\n--- RESULTADO ---" << endl;
    cout << "El promedio final es: " << promedio << endl;

    if (promedio >= 10.5) {
        cout << "Estado: Aprobado" << endl;
    } else {
        cout << "Estado: Desaprobado" << endl;
    }
}

int main() {
    int cantidad;
    cout << "Ingrese la cantidad de notas a evaluar: ";
    cin >> cantidad;

    double notas[100];
    for (int i = 0; i < cantidad && i < 100; i++) {
        cout << "Ingrese la nota " << i + 1 << ": ";
        cin >> notas[i];
    }

    double promedio = calcular_promedio(notas, cantidad);
    mostrar_resultado(promedio);

    cin.ignore();
    cout << "\nPresiona Enter para salir...";
    cin.get();

    return 0;
}