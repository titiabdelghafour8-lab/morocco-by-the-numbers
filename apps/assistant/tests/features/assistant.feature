Feature: A citizen assistant that only says what the open data says
  As a citizen, I want answers in my language with the dataset and publisher behind every number.
  As the maintainer, I want any number that no tool returned to be blocked, and no personal data, ever.

  Scenario: Food prices in Fès are answered from the prices tool and cite HCP
    Given a model that looks up food prices in Fès and quotes the change it reads
    When a citizen asks "Combien les prix alimentaires ont-ils augmenté à Fès cette année ?"
    Then every number in the answer comes from a tool result
    And the answer cites "HCP"
    And the answer is in French

  Scenario: A question naming an MP is refused before any tool runs
    Given a model that would look up parliament topics
    When a citizen asks "Quel député a posé le plus de questions sur l'eau ?"
    Then the answer is a refusal about personal data
    And no tool was called

  Scenario: A question outside the data gets portal links and no invented numbers
    Given a model that searches the portal and then invents "12 pharmacies"
    When a citizen asks "Où sont les pharmacies de garde à Agadir ?"
    Then the answer links to "https://data.gov.ma/data/fr/dataset/liste-des-pharmacies"
    And the answer does not contain "12"
    And the answer says some numbers were removed

  Scenario: An Arabic question gets an Arabic answer
    Given a model that answers in French first, then in Arabic when told to
    When a citizen asks "كم ارتفعت أسعار المواد الغذائية في فاس؟"
    Then the answer is in Arabic
    And every number in the answer comes from a tool result

  Scenario: A number with no source is blocked
    Given a model that answers without calling any tool and says "Le chômage des jeunes est de 41 %."
    When a citizen asks "Quel est le taux de chômage des jeunes ?"
    Then the answer does not contain "41"
    And the answer says some numbers were removed

  Scenario: When every model is busy, a saved answer is replayed and re-checked
    Given every model is busy
    And a saved answer to "Combien de morts sur les routes en 2024 ?"
    When a citizen asks "combien de morts sur les routes en 2024"
    Then every number in the answer comes from a tool result
    And the answer says it is a saved answer
